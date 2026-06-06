import asyncio
import json
import random
import re
import shutil
import subprocess
import time
import traceback
from pathlib import Path

from .config import LOGS_DIR
from .llm_client import LLMClient
from .models import DebateEvent
from .tts_manager import PiperTTSManager


def split_tts_sentences(text: str) -> list[tuple[str, str]]:
    import re as _re
    parts = _re.split(r'(?<=[.!?])(?P<gap>\s+)', text)
    sentences = []
    for index in range(0, len(parts), 2):
        sentence = parts[index]
        separator = parts[index + 1] if index + 1 < len(parts) else ''
        sentences.append((sentence, separator))
    return sentences


class DebateEngine:
    META_PREFIX_PATTERNS = (
        r'^review against constraints:\s*',
        r'^check constraints:\s*',
        r'^constraints met\.?\s*',
        r'^all constraints met\.?\s*',
        r'^final output(?: generation)?:\s*',
        r'^draft(?: construction)?:\s*',
        r"^here'?s a version:\s*",
        r"^here'?s the version:\s*",
    )

    def __init__(self, settings, advisors, llm: LLMClient, tts: PiperTTSManager | None):
        self.settings = settings
        self.advisors = {a.id: a for a in advisors}
        self.llm = llm
        self.tts = tts

    async def emit(self, session, type_, content=None, advisor=None, meta=None, audio_url=None):
        event = DebateEvent(
            id=f"evt-{len(session.events)+1}",
            type=type_,
            timestamp=time.time(),
            advisor_id=advisor.id if advisor else None,
            advisor_name=advisor.name if advisor else None,
            content=content,
            audio_url=audio_url,
            meta=meta or {},
        )
        session.events.append(event)
        await session.queue.put(event)
        return event

    def transcript_text(self, session):
        lines = []
        for evt in session.events:
            if evt.type == 'message' and evt.content:
                lines.append(f"{evt.advisor_name}: {evt.content}")
        return "\n\n".join(lines)

    def roster_text(self, advisors):
        return "\n".join([f"- {a.name} ({a.title}): {a.description}" for a in advisors])

    def message_events(self, session):
        return [evt for evt in session.events if evt.type == 'message' and evt.content]

    def format_message_list(self, events, fallback: str):
        if not events:
            return fallback
        return "\n".join([f"- {evt.advisor_name}: {evt.content}" for evt in events])

    def conversation_timeline_text(self, session):
        timeline = []
        for evt in self.message_events(session):
            round_index = evt.meta.get('round') if isinstance(evt.meta, dict) else None
            round_prefix = f"[{round_index}. kor] " if round_index else ''
            timeline.append(f"{round_prefix}{evt.advisor_name}: {evt.content}")
        return "\n".join(timeline) if timeline else 'Meg nincs elozo uzenet.'

    def choose_turn_profile(self, session, advisor, round_index, message_events):
        closing_turn = bool(session.stop_requested)
        others_spoke = any(evt.advisor_id != advisor.id for evt in message_events)

        if closing_turn:
            profiles = [
                {'label': 'rovid zaro', 'instruction': 'Zarj 2-3 tomorr mondatban.', 'max_tokens': 200, 'temperature_delta': 0.05},
                {'label': 'zaro ajanlas', 'instruction': 'Adj egy rovid ajanlatot 2-3 mondatban.', 'max_tokens': 250, 'temperature_delta': 0.05},
                {'label': 'zaro kerdessel', 'instruction': 'Zarj egy gondolatebreszto kerdessel.', 'max_tokens': 200, 'temperature_delta': 0.1},
            ]
            weights = [40, 35, 25]
        elif round_index == 1 and not others_spoke:
            profiles = [
                {'label': 'tomor nyitas', 'instruction': 'Nyiss 2-3 mondattal, egyertelmuu allasponttal.', 'max_tokens': 300, 'temperature_delta': 0.1},
                {'label': 'kifejtett nyitas', 'instruction': 'Fejts ki 3-4 mondatot, allasponttal es indoklassal.', 'max_tokens': 400, 'temperature_delta': 0.05},
            ]
            weights = [40, 60]
        else:
            profiles = [
                {'label': 'tomor reakcio', 'instruction': 'Reagalj 1-2 tomor mondattal.', 'max_tokens': 200, 'temperature_delta': 0.15},
                {'label': 'epitett valasz', 'instruction': 'Fejts ki 2-3 mondatot, reagalva az elozo szolora.', 'max_tokens': 350, 'temperature_delta': 0.1},
                {'label': 'kifejtett elemzes', 'instruction': 'Adj egy 3-4 mondatos elemzest vagy valaszt.', 'max_tokens': 400, 'temperature_delta': 0.05},
            ]
            weights = [25, 45, 30]

        return random.choices(profiles, weights=weights, k=1)[0]

    def choose_turn_speech_act(self, session, advisor, round_index, message_events):
        closing_turn = bool(session.stop_requested)
        others_spoke = any(evt.advisor_id != advisor.id for evt in message_events)

        if closing_turn:
            acts = [
                {'label': 'hatarozot osszefolalas', 'instruction': 'Adj egy rovid ajanlatot, figyelmeztetest vagy dontesst imperatif formaban.', 'temperature_delta': 0.05},
                {'label': 'reakcio majd utasitas', 'instruction': 'Gyors reakcio a vitara, majd mondd meg a csoportnak, mit tegyen.', 'temperature_delta': 0.05},
                {'label': 'zaro kihivo kerdes', 'instruction': 'Hagyj egy eles megoldatlan kerdest. Kerdojelel zarj.', 'temperature_delta': 0.1},
                {'label': 'hatarozott zaro sor', 'instruction': 'Egy vegso sor tisztan, tomor osszefolalas nelkul.', 'temperature_delta': 0.0},
            ]
            weights = [35, 25, 15, 25]
        elif round_index == 1 and not others_spoke:
            acts = [
                {'label': 'provokatif nyito kerdes', 'instruction': 'Nyiss a szobat egy kozvetlen kerdessel, kerdojelel zarj.', 'temperature_delta': 0.1},
                {'label': 'napirend-beallito imperatif', 'instruction': 'Mondd meg a szobanak, mit vizsgaljon, hasonlitson ossze, vagy keruljoen el.', 'temperature_delta': 0.1},
                {'label': 'eles nyito allitas', 'instruction': 'Nyiss egy eles allitassal, kifogassal vagy keretezessel.', 'temperature_delta': 0.05},
                {'label': 'szkeptikus kihivas', 'instruction': 'Nyiss egy rovid szkeptikus visszautasitassal, ne pedig kidolgozott magyarazattal.', 'temperature_delta': 0.1},
            ]
            weights = [28, 24, 28, 20]
        elif others_spoke:
            acts = [
                {'label': 'kozvetlen kerdes', 'instruction': 'Kerdezz rovid kozvetlen kerdest egy tanacadotol. Kerdojelel zarj.', 'temperature_delta': 0.12},
                {'label': 'reakcio majd kerdes', 'instruction': 'Gyors reakcio, majd egy koveto kerdes.', 'temperature_delta': 0.1},
                {'label': 'imperatif nyomas', 'instruction': 'Rovid imperatif vagy javaslat a vita elorehozasara.', 'temperature_delta': 0.08},
                {'label': 'reakcio majd utasitas', 'instruction': 'Gyors reakcio, majd mondd meg a csoportnak vagy egy tanacadoanak, mit tegyen.', 'temperature_delta': 0.08},
                {'label': 'megszakito javitas', 'instruction': 'Rovid javitas, kifagas vagy szkeptikus toredk. Ne magyarazd tul.', 'temperature_delta': 0.08},
                {'label': 'tomor allitas', 'instruction': 'Egyszeruu allitas, de tartsd beszedesnek, megszakithatonak.', 'temperature_delta': 0.0},
            ]
            weights = [24, 20, 20, 16, 12, 8]
        else:
            acts = [
                {'label': 'eles allitas', 'instruction': 'Egy eroos beszeedes pont, es allj le.', 'temperature_delta': 0.05},
                {'label': 'provokatif kerdes', 'instruction': 'Tedd fel a pontot kozvetlen kerdesekent a szoba fele. Kerdojelel zarj.', 'temperature_delta': 0.1},
                {'label': 'imperatif javaslat', 'instruction': 'Egy konkret lepesre batorits imperatif formaban.', 'temperature_delta': 0.08},
            ]
            weights = [40, 35, 25]

        return random.choices(acts, weights=weights, k=1)[0]

    def immediate_previous_turn(self, advisor, message_events):
        for evt in reversed(message_events):
            if evt.advisor_id == advisor.id:
                continue
            content = re.sub(r'\s+', ' ', (evt.content or '').strip())
            return {
                'advisor_name': evt.advisor_name or 'Egy masik tanacado',
                'content': content,
                'asked_question': bool(re.search(r'[?]', content)),
            }
        return None

    def choose_turn_reply_mode(self, previous_turn):
        if not previous_turn:
            return {
                'label': 'nyito lepes',
                'instruction': 'Te nyitod a viitat. Keress egy eles szoget, es batorij valaszra.',
                'temperature_delta': 0.05,
            }

        if previous_turn['asked_question']:
            modes = [
                {'label': 'kozvetlen valasz', 'instruction': 'Eloszor valaszolj az elozo tanacado kerdesere. Ne keruld.', 'temperature_delta': 0.05},
                {'label': 'valasz majd kihivas', 'instruction': 'Adj kozvetlen valaszt, majd roviden kerdojelezd meg a kerdes mogotti feltetelestest.', 'temperature_delta': 0.08},
                {'label': 'valasz majd koveto kerdes', 'instruction': 'Valaszolj roviden, majd tegyel fel egy elesebb koveto kerdest.', 'temperature_delta': 0.1},
                {'label': 'reszleges valasz kovetkezmenynyel', 'instruction': 'Valaszolj a kerdesre, majd mondd meg a legfontosabb kovetkezmenyt vagy trade-offot.', 'temperature_delta': 0.06},
            ]
            weights = [40, 20, 25, 15]
        else:
            modes = [
                {'label': 'kozvetlen reakcio', 'instruction': 'Reagalj az elozo tanacado tenyleges allitasara, ne csak az altalanos temara.', 'temperature_delta': 0.05},
                {'label': 'egyetartes vagy nem indokkal', 'instruction': 'Mondd meg, hogy egyetertesz-e vagy sem az elozo fordulooval, majd indokold.', 'temperature_delta': 0.06},
                {'label': 'epites egy pontra', 'instruction': 'Vegyel egy konkret pontot az elozo fordulobol, es fejtsd tovabb.', 'temperature_delta': 0.05},
                {'label': 'javitas vagy cafolat', 'instruction': 'Javits vagy cafolj egy konkret reszt az elozo forduloban. Ne kezd ujra a temat nullarol.', 'temperature_delta': 0.08},
                {'label': 'elismeres majd atiranyitas', 'instruction': 'Atiranyithatsz, de csak miutan kifejezetten elismered, amit az elozo szolo mondott.', 'temperature_delta': 0.07},
            ]
            weights = [34, 24, 18, 16, 8]

        return random.choices(modes, weights=weights, k=1)[0]

    def finalize_turn_text(self, text: str) -> str:
        cleaned = re.sub(r'\s+', ' ', (text or '').strip())
        cleaned = re.sub(r'^[-*\u2022]+\s*', '', cleaned)
        if re.match(r'^(wait|ok|okay|actually|let\'s|lets|here\'s|heres|i\'d|id|try this|better|more)\b', cleaned, re.IGNORECASE):
            quoted_candidates = [c.strip() for c in re.findall(r'["\u201c](.+?)["\u201d]', cleaned) if c.strip()]
            if quoted_candidates:
                cleaned = max(quoted_candidates, key=len)

        cleaned = self.strip_meta_prefixes(cleaned)
        cleaned = cleaned.strip('"\u201c\u201d\' ')
        if not cleaned:
            return ''

        trimmed_sentences = []
        for sentence, separator in split_tts_sentences(cleaned):
            chunk = re.sub(r'^[-*\u2022]+\s*', '', f'{sentence}{separator}'.strip())
            if not chunk:
                continue
            trimmed_sentences.append(chunk)
            if len(trimmed_sentences) >= 4:
                break

        if trimmed_sentences:
            return ' '.join(trimmed_sentences).strip()
        return cleaned

    def strip_meta_prefixes(self, text: str) -> str:
        working = (text or '').strip()
        if not working:
            return ''

        changed = True
        while changed:
            changed = False
            for pattern in self.META_PREFIX_PATTERNS:
                updated = re.sub(pattern, '', working, count=1, flags=re.IGNORECASE).strip()
                if updated != working:
                    working = updated
                    changed = True
            updated = re.sub(
                r'^(?:review against constraints|check constraints|constraints met|all constraints met)[^.!?]*[.!?]\s*',
                '', working, count=1, flags=re.IGNORECASE,
            ).strip()
            if updated != working:
                working = updated
                changed = True

        return working

    def build_turn_messages(self, session, advisor, round_label, conversation_history,
                            language_context, own_history, others_history, previous_turn,
                            turn_profile, turn_speech_act, turn_reply_mode):
        system = (
            f"{advisor.llm_prompt.strip()}\n\n"
            f"FONTOS: Mindig MAGYARUL valaszolj. Soha ne irj kinai karaktereket.\n"
            f"- Maradj a teman, ne terj el.\n"
            f"- Reagalj az elozo szolo gondolataira.\n"
            f"- Legy konkret es ervelj.\n"
            f"- Ne irj <think> blokkot vagy belso gondolkodast.\n"
            f"- Ne ismetelj magad.\n"
            f"- Valaszolj 2-4 mondatban."
        )
        user = f'''Tema: {session.topic}

Resztvevok:
{self.roster_text([self.advisors[x] for x in session.advisor_ids])}

Kor: {round_label}

Elozo szolo: {f"{previous_turn['advisor_name']}: {previous_turn['content']}" if previous_turn else 'Nyitod a beszelgetest.'}

Masok mondtak eddig:
{others_history}

Teljes beszelgetes:
{conversation_history or 'Meg nincs elozo uzenet.'}

A feladatod: {turn_reply_mode['instruction']} {turn_profile['instruction']} {turn_speech_act['instruction']}

Valaszolj magyarul, 2-4 mondatban. Ne ismetelj magad.'''
        return system, user

    def detect_topic_language(self, text: str):
        if re.search(r'[\u4e00-\u9fff]', text):
            return {'prompt_name': 'Kinai', 'summary_name': 'Kinai', 'tts_code': 'zh'}
        lowered = f" {text.casefold()} "
        hungarian_markers = [' es ', ' hogy ', ' nem ', ' az ', ' egy ', ' mi ', ' mit ', ' miert ', ' legyen ', ' fontos ']
        if any(ch in lowered for ch in 'aeiooouuu') or any(marker in lowered for marker in hungarian_markers):
            return {'prompt_name': 'Magyar', 'summary_name': 'Magyar', 'tts_code': 'hu'}
        english_markers = [' the ', ' and ', ' why ', ' what ', ' should ', ' important ', ' is ', ' are ', ' in ']
        if any(marker in lowered for marker in english_markers):
            return {'prompt_name': 'Angol', 'summary_name': 'Angol', 'tts_code': 'en'}
        return {'prompt_name': 'Magyar', 'summary_name': 'Magyar', 'tts_code': 'hu'}

    def format_error(self, exc: Exception) -> str:
        message = str(exc).strip()
        return message if message else f'{exc.__class__.__name__} (nincs reszletes hibauzenet)'

    def write_error_log(self, session, exc: Exception) -> Path:
        log_path = LOGS_DIR / f'debate-{session.id}.log'
        details = traceback.format_exc()
        log_path.write_text(details, encoding='utf-8')
        return log_path

    def podcast_concat_entry(self, relative_audio_path: str) -> str:
        audio_path = (Path(__file__).resolve().parent.parent / relative_audio_path).resolve()
        return f"file '{audio_path.as_posix()}'"

    def export_podcast_audio(self, concat_list: Path, podcast_path: Path):
        ffmpeg_path = shutil.which('ffmpeg')
        if not ffmpeg_path:
            raise FileNotFoundError('ffmpeg nincs a PATH-ban.')
        proc = subprocess.run(
            [ffmpeg_path, '-y', '-f', 'concat', '-safe', '0',
             '-i', str(concat_list), '-c', 'copy', str(podcast_path)],
            capture_output=True, text=True, encoding='utf-8', errors='ignore', check=False,
        )
        if proc.returncode != 0:
            stderr_text = (proc.stderr or '').strip()
            stderr_line = stderr_text.splitlines()[-1] if stderr_text else f'ffmpeg exit code {proc.returncode}'
            raise RuntimeError(stderr_line)

    async def generate_turn(self, session, advisor, round_index, round_label,
                            conversation_history, language_context):
        message_events = self.message_events(session)
        own_history = self.format_message_list(
            [evt for evt in message_events if evt.advisor_id == advisor.id], 'Meg nem szoltam.')
        others_history = self.format_message_list(
            [evt for evt in message_events if evt.advisor_id != advisor.id], 'Mas meg nem szolt.')
        previous_turn = self.immediate_previous_turn(advisor, message_events)
        turn_profile = self.choose_turn_profile(session, advisor, round_index, message_events)
        turn_speech_act = self.choose_turn_speech_act(session, advisor, round_index, message_events)
        turn_reply_mode = self.choose_turn_reply_mode(previous_turn)
        turn_temperature = min(1.1, max(0.35,
            self.settings.temperature
            + turn_profile['temperature_delta']
            + turn_speech_act['temperature_delta']
            + turn_reply_mode['temperature_delta']
        ))
        turn_max_tokens = min(self.settings.max_tokens_per_turn, turn_profile['max_tokens'])
        system, user = self.build_turn_messages(
            session, advisor, round_label, conversation_history, language_context,
            own_history, others_history, previous_turn, turn_profile, turn_speech_act, turn_reply_mode,
        )
        messages = [
            {'role': 'system', 'content': system},
            {'role': 'user', 'content': user},
        ]
        try:
            response = await self.llm.chat(messages=messages, temperature=turn_temperature, max_tokens=turn_max_tokens)
            return self.finalize_turn_text(response)
        except Exception as exc:
            print(f'[DebateEngine] generate_turn elso kisrelet hiba: {exc}. Ujra alacsonyabb parametertekkel.')
            response = await self.llm.chat(
                messages=messages,
                temperature=min(turn_temperature, 0.65),
                max_tokens=max(48, int(turn_max_tokens * 0.85)),
            )
            return self.finalize_turn_text(response)

    async def synthesize_message_audio(self, session, event, language_context):
        if not self.tts or not self.tts.enabled:
            return None
        advisor = self.advisors.get(event.advisor_id)
        if not advisor:
            return None
        try:
            audio_path = await self.tts.synthesize(
                text=event.content or '',
                advisor_id=advisor.id,
                prefix=f"{session.id}",
                piper_voice=getattr(advisor, 'piper_voice', ''),
            )
            if audio_path:
                rel = Path(audio_path).resolve().relative_to(Path(__file__).resolve().parent.parent)
                return await self.emit(session, 'audio_ready', advisor=advisor,
                                       meta={'event_id': event.id},
                                       audio_url='/' + str(rel).replace('\\', '/'))
        except Exception as exc:
            await self.emit(session, 'warning', content=f'Piper hiba {advisor.name} hangjanol: {exc}')
        return None

    async def wait_for_client_continue(self, session, event_id: str | None):
        session.waiting_for_client = True
        session.waiting_event_id = event_id
        session.continue_event.clear()
        await self.emit(session, 'awaiting_continue',
                        content='Varakozas a lejatszas vegere...', meta={'event_id': event_id})
        await session.continue_event.wait()
        session.waiting_for_client = False
        session.waiting_event_id = None

    async def summarize(self, session, language_context):
        selected = [self.advisors[x] for x in session.advisor_ids]
        transcript = self.transcript_text(session)
        system = 'Egy szakerto vita-szintetizator vagy. Csak ervenyes JSON-t adj vissza.'
        user = f'''Tema: {session.topic}

Resztvevok:
{self.roster_text(selected)}

Atirat:
{transcript}

Keszits egy JSON objektumot ezzel a semava:
{{
  "advisor_summaries": [
    {{"advisor": "nev", "summary": "rovid bekezdees", "strongest_ideas": ["otlet1", "otlet2"]}}
  ],
  "overview": "1 rovid bekezdees",
  "consensus": ["..."],
  "disagreements": ["..."],
  "final_evaluations": ["..."],
  "recommended_next_steps": ["..."]
}}

Kovetelmenyeek:
- Irj {language_context['summary_name']} nyelven.
- Legy konkret, ne generikus.
- Ragadd meg, mit minden tanacado hansulyozott.
- Tartsd a strongest_ideas tomornek, de konkretnak.
- A final_evaluations-ben emitsd meg, melyik nezopont volt a legdonteshozatalilag hasznosabb es miert.'''
        return await self.llm.chat_json(
            messages=[{'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
            temperature=self.settings.summary_temperature,
            max_tokens=1200,
        )

    async def write_artifacts(self, session, summary):
        out_dir = session.ensure_dir()
        export_warnings = []
        transcript_path = out_dir / 'transcript.txt'
        transcript_path.write_text(self.transcript_text(session), encoding='utf-8')
        summary_path = out_dir / 'summary.md'
        md = [f"# {self.settings.meeting_name}", '', f"Tema: {session.topic}", '']
        md.append('## Attekintes')
        md.append(summary.get('overview', ''))
        md.append('')
        md.append('## Tanacadonkenti osszegzes')
        for item in summary.get('advisor_summaries', []):
            md.append(f"### {item.get('advisor', 'Ismeretlen')}")
            md.append(item.get('summary', ''))
            strongest = item.get('strongest_ideas', [])
            if strongest:
                md.append('Eros gondolatok:')
                for idea in strongest:
                    md.append(f"- {idea}")
            md.append('')
        for key, title in [
            ('consensus', 'Konszenzus'),
            ('disagreements', 'Nezeltteresek'),
            ('final_evaluations', 'Vegso ertekelesek'),
            ('recommended_next_steps', 'Javasolt lepesek'),
        ]:
            md.append(f"## {title}")
            for item in summary.get(key, []):
                md.append(f"- {item}")
            md.append('')
        summary_path.write_text("\n".join(md), encoding='utf-8')

        wavs = []
        for evt in session.events:
            if evt.type == 'audio_ready' and evt.audio_url:
                wavs.append(evt.audio_url.lstrip('/'))
        podcast_path = None
        if wavs:
            concat_list = out_dir / 'podcast_concat.txt'
            concat_list.write_text("\n".join([self.podcast_concat_entry(w) for w in wavs]), encoding='utf-8')
            podcast_path = out_dir / 'podcast.wav'
            try:
                await asyncio.to_thread(self.export_podcast_audio, concat_list, podcast_path)
            except Exception as exc:
                export_warnings.append(f'Podcast export hiba: {self.format_error(exc)}')
                if podcast_path.exists():
                    podcast_path.unlink()
                podcast_path = None

        session.final_payload = {
            'summary': summary,
            'transcript_url': f"/app/generated/debates/{session.id}/transcript.txt",
            'summary_url': f"/app/generated/debates/{session.id}/summary.md",
            'podcast_url': f"/app/generated/debates/{session.id}/podcast.wav" if podcast_path and podcast_path.exists() else None,
            'scores': session.scores,
        }
        return export_warnings

    async def run(self, session):
        session.status = 'running'
        try:
            await self.emit(session, 'status', content='A vita elindult.')
            selected = [self.advisors[x] for x in session.advisor_ids if x in self.advisors]
            language_context = self.detect_topic_language(session.topic)
            round_index = 0
            stop_now = False
            while True:
                round_index += 1
                for advisor in selected:
                    if session.stop_requested:
                        if session.stop_budget_remaining is None:
                            session.stop_budget_remaining = self.settings.closure_extra_turns
                        if session.stop_budget_remaining <= 0:
                            stop_now = True
                            break
                    conversation_history = self.conversation_timeline_text(session)
                    turn = await self.generate_turn(
                        session, advisor, round_index,
                        'zarokor' if session.stop_requested else f"{round_index}. kor",
                        conversation_history, language_context,
                    )
                    event = await self.emit(session, 'message', content=turn, advisor=advisor,
                                           meta={'round': round_index, 'closing': bool(session.stop_requested)})
                    audio_event = await self.synthesize_message_audio(session, event, language_context)
                    if audio_event:
                        await self.wait_for_client_continue(session, audio_event.meta.get('event_id'))
                    elif self.tts and self.tts.enabled:
                        await self.emit(session, 'warning',
                                        content=f'Nem keszult hang {advisor.name} megszolalasahoz, ezert a vita tovabblep.')
                    if session.stop_requested and session.stop_budget_remaining is not None:
                        session.stop_budget_remaining -= 1
                if stop_now:
                    break

            await self.emit(session, 'status', content='Osszegzes keszul...')
            summary = await self.summarize(session, language_context)
            export_warnings = await self.write_artifacts(session, summary)
            for warning in export_warnings:
                await self.emit(session, 'warning', content=warning)
            await self.emit(session, 'summary', content=summary.get('overview', ''),
                            meta={**session.final_payload, 'summary': summary})
            session.status = 'completed'
            await self.emit(session, 'complete', content='A vita lezarult.', meta=session.final_payload)

        except Exception as exc:
            error_message = self.format_error(exc)
            error_log_path = self.write_error_log(session, exc)
            session.status = 'failed'
            session.final_payload = {
                'error': error_message,
                'scores': session.scores,
                'error_log': str(error_log_path.relative_to(Path(__file__).resolve().parent.parent)),
            }
            await self.emit(session, 'warning',
                            content=f'Hiba tortent a vita kozben: {error_message}. Reszletek: {session.final_payload["error_log"]}')
            await self.emit(session, 'complete', content='A vita hibaval leaallt.', meta=session.final_payload)
