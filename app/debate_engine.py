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
        self.tts_tasks = []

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
            round_prefix = f"[{round_index}. kör] " if round_index else ''
            timeline.append(f"{round_prefix}{evt.advisor_name}: {evt.content}")
        return "\n".join(timeline) if timeline else 'Még nincs előző üzenet.'

    def choose_turn_profile(self, session, advisor, round_index, message_events):
        """Turn profile kiválasztása — NPU optimalizált, magas max_tokens-szel."""
        closing_turn = bool(session.stop_requested)
        others_spoke = any(evt.advisor_id != advisor.id for evt in message_events)

        if closing_turn:
            profiles = [
                {'label': 'rövid záró', 'instruction': 'Zárj 2-3 tömör mondatban.', 'max_tokens': 200, 'temperature_delta': 0.05},
                {'label': 'záró ajánlással', 'instruction': 'Adj egy rövid ajánlást 2-3 mondatban.', 'max_tokens': 250, 'temperature_delta': 0.05},
                {'label': 'záró kérdéssel', 'instruction': 'Zárj egy gondolatébresztő kérdéssel.', 'max_tokens': 200, 'temperature_delta': 0.1},
            ]
            weights = [40, 35, 25]
        elif round_index == 1 and not others_spoke:
            # Nyitó kör — hosszabb válasz joga van
            profiles = [
                {'label': 'tömör nyitás', 'instruction': 'Nyiss 2-3 mondattal, egyértelmű állásponttal.', 'max_tokens': 300, 'temperature_delta': 0.1},
                {'label': 'kifejtett nyitás', 'instruction': 'Fejts ki 3-4 mondatot, állásponttal és indoklással.', 'max_tokens': 400, 'temperature_delta': 0.05},
            ]
            weights = [40, 60]
        else:
            # Középső körök — reagálás, építés
            profiles = [
                {'label': 'tömór reakció', 'instruction': 'Reagálj 1-2 tömör mondattal.', 'max_tokens': 200, 'temperature_delta': 0.15},
                {'label': 'épített válasz', 'instruction': 'Fejts ki 2-3 mondatot, reagálva az előző szólóra.', 'max_tokens': 350, 'temperature_delta': 0.1},
                {'label': 'kifejtett elemzés', 'instruction': 'Adj egy 3-4 mondatos elemzést vagy választ.', 'max_tokens': 400, 'temperature_delta': 0.05},
            ]
            weights = [25, 45, 30]

        return random.choices(profiles, weights=weights, k=1)[0]

    def choose_turn_speech_act(self, session, advisor, round_index, message_events):
        closing_turn = bool(session.stop_requested)
        others_spoke = any(evt.advisor_id != advisor.id for evt in message_events)

        if closing_turn:
            acts = [
                {'label': 'határozott imperatív összefoglalás', 'instruction': 'Adj egy rövid ajánlást, figyelmeztetést vagy döntést imperatív formában.', 'temperature_delta': 0.05},
                {'label': 'rövid reakció majd utasítás', 'instruction': 'Reagálj rövidre a vitára, majd mondd meg a csoportnak, mit tegyen.', 'temperature_delta': 0.05},
                {'label': 'záró kihívó kérdés', 'instruction': 'Hagyj egy éles megoldatlan kérdést. Kérdőjellel zárj.', 'temperature_delta': 0.1},
                {'label': 'egyszerű határozott záró sor', 'instruction': 'Egy végső sor tisztán, tömör összefoglalás nélkül.', 'temperature_delta': 0.0},
            ]
            weights = [35, 25, 15, 25]
        elif round_index == 1 and not others_spoke:
            acts = [
                {'label': 'provokatív nyitó kérdés', 'instruction': 'Nyiss a szobát egy közvetlen kérdésselegy kérdőjellel.', 'temperature_delta': 0.1},
                {'label': 'napirend-beállító imperatív', 'instruction': 'Mondd meg a szobának, mit vizsgáljon, hasonlítson össze, vagy kerüljön el.', 'temperature_delta': 0.1},
                {'label': 'éles nyitó állítás', 'instruction': 'Nyiss egy éles állítással, kifogással vagy keretezéssel.', 'temperature_delta': 0.05},
                {'label': 'szkeptikus kihívás', 'instruction': 'Nyiss egy rövid szkeptikus visszautasítással, ne pedig kidolgozott magyarázattal.', 'temperature_delta': 0.1},
            ]
            weights = [28, 24, 28, 20]
        elif others_spoke:
            acts = [
                {'label': 'közvetlen kérdés egy másik tanácsadónak', 'instruction': 'Kérdezz rövid közvetlen kérdést egy tanácsadótól. Kérdőjellel zárj.', 'temperature_delta': 0.12},
                {'label': 'rövid reakció majd kérdés', 'instruction': 'Gyors reakció, majd egy követő kérdés.', 'temperature_delta': 0.1},
                {'label': 'imperatív nyomás', 'instruction': 'Rövid imperatív vagy javaslat a vita előrehozására.', 'temperature_delta': 0.08},
                {'label': 'rövid reakció majd utasítás', 'instruction': 'Gyors reakció, majd mondd meg a csoportnak vagy egy tanácsadónak, mit tegyen.', 'temperature_delta': 0.08},
                {'label': 'megszakító javítás vagy kifogás', 'instruction': 'Rövid javítás, kifogás vagy szkeptikus töredék. Ne magyarázd túl.', 'temperature_delta': 0.08},
                {'label': 'tömör egyszerű állítás', 'instruction': 'Egyszerű állítás, de tartsd beszédesnek, megszakíthatónak.', 'temperature_delta': 0.0},
            ]
            weights = [24, 20, 20, 16, 12, 8]
        else:
            acts = [
                {'label': 'éles állítás', 'instruction': 'Egy erős beszédes pont, és állj le.', 'temperature_delta': 0.05},
                {'label': 'provokatív kérdés', 'instruction': 'Kereszd a pontot közvetlen kérdésként a szoba felé. Kérdőjellel zárj.', 'temperature_delta': 0.1},
                {'label': 'imperatív javaslat', 'instruction': 'Egy konkret lépésre bátoríts imperatív formában.', 'temperature_delta': 0.08},
            ]
            weights = [40, 35, 25]

        return random.choices(acts, weights=weights, k=1)[0]

    def immediate_previous_turn(self, advisor, message_events):
        for evt in reversed(message_events):
            if evt.advisor_id == advisor.id:
                continue
            content = re.sub(r'\s+', ' ', (evt.content or '').strip())
            return {
                'advisor_name': evt.advisor_name or 'Egy másik tanácsadó',
                'content': content,
                'asked_question': bool(re.search(r'[?？]', content)),
            }
        return None

    def choose_turn_reply_mode(self, previous_turn):
        if not previous_turn:
            return {
                'label': 'nyitó lépés',
                'instruction': 'Te nyitod a vitát. Keress egy éles szöget, és bátoríj válaszra.',
                'temperature_delta': 0.05,
            }

        if previous_turn['asked_question']:
            modes = [
                {'label': 'közvetlen válasz', 'instruction': 'Először válaszolj az előző tanácsadó kérdésére. Ne kerüld.', 'temperature_delta': 0.05},
                {'label': 'válasz majd kihívás', 'instruction': 'Adj közvetlen választ, majd rövidre kérdőjelezd meg a kérdés mögötti feltételezést.', 'temperature_delta': 0.08},
                {'label': 'válasz majd követő kérdés', 'instruction': 'Válaszolj rövidre, majd tegyél fel egy élesebb követő kérdést.', 'temperature_delta': 0.1},
                {'label': 'részleges válasz következménnyel', 'instruction': 'Válaszolj a kérdésre, majd mondd meg a legfontosabb következményt vagy trade-offot.', 'temperature_delta': 0.06},
            ]
            weights = [40, 20, 25, 15]
        else:
            modes = [
                {'label': 'közvetlen válasz az utolsó állításra', 'instruction': 'Reagálj az előző tanácsadó tényleges állítására, ne csak az általános témára.', 'temperature_delta': 0.05},
                {'label': 'egyetértés vagy nem egyetértés indokkal', 'instruction': 'Mondd meg, hogy egyetértsz-e vagy sem az előző fordulóval, majd indokold.', 'temperature_delta': 0.06},
                {'label': 'egy konkron pontra építés', 'instruction': 'Vegyél egy konkrét pontot az előző fordulóból, és fejtsd tovább.', 'temperature_delta': 0.05},
                {'label': 'javítás vagy cáfolat', 'instruction': 'Javíts vagy cáfolj egy konkrét részt az előző fordulóban. Ne kezd újra a témát nulláról.', 'temperature_delta': 0.08},
                {'label': 'elismerés majd átirányítás', 'instruction': 'Átirányíthatsz, de csak miután kifejezetten elismered, amit az előző szóló mondott.', 'temperature_delta': 0.07},
            ]
            weights = [34, 24, 18, 16, 8]

        return random.choices(modes, weights=weights, k=1)[0]

    def finalize_turn_text(self, text: str) -> str:
        cleaned = re.sub(r'\s+', ' ', (text or '').strip())
        cleaned = re.sub(r'^[-*•]+\s*', '', cleaned)
        if re.match(r'^(wait|ok|okay|actually|let\'s|lets|here\'s|heres|i\'d|id|try this|better|more)\b', cleaned, re.IGNORECASE):
            quoted_candidates = [candidate.strip() for candidate in re.findall(r'["\u201c](.+?)["\u201d]', cleaned) if candidate.strip()]
            if quoted_candidates:
                cleaned = max(quoted_candidates, key=len)

        cleaned = self.strip_meta_prefixes(cleaned)
        cleaned = cleaned.strip('"\u201c\u201d\' ')
        if not cleaned:
            return ''

        trimmed_sentences = []
        for sentence, separator in split_tts_sentences(cleaned):
            chunk = re.sub(r'^[-*•]+\s*', '', f'{sentence}{separator}'.strip())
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
                '',
                working,
                count=1,
                flags=re.IGNORECASE,
            ).strip()
            if updated != working:
                working = updated
                changed = True

        return working

    def build_turn_messages(
        self,
        session,
        advisor,
        round_label,
        conversation_history,
        language_context,
        own_history,
        others_history,
        previous_turn,
        turn_profile,
        turn_speech_act,
        turn_reply_mode,
    ):
        system = (
            f"{advisor.llm_prompt.strip()}\n\n"
            f"FONTOS: Mindig MAGYARUL válaszolj. Soha ne írj kínai karaktereket.\n"
            f"- Maradj a témán, ne térj el.\n"
            f"- Reagálj az előző szóló gondolataira.\n"
            f"- Légy konkrét és érvelj.\n"
            f"- Ne írj <think> blokkot vagy belső gondolkodást.\n"
            f"- Ne ismételd magad.\n"
            f"- Válaszolj 2-4 mondatban."
        )
        user = f'''Téma: {session.topic}

Résztvevők:
{self.roster_text([self.advisors[x] for x in session.advisor_ids])}

Kör: {round_label}

Előző szóló: {f"{previous_turn['advisor_name']}: {previous_turn['content']}" if previous_turn else 'Nyitod a beszélgetést.'}

Mások mondták eddig:
{others_history}

Teljes beszélgetés:
{conversation_history or 'Még nincs előző üzenet.'}

A feladatod: {turn_reply_mode['instruction']} {turn_profile['instruction']} {turn_speech_act['instruction']}

Válaszolj magyarul, 2-4 mondatban. Ne ismételd magad.'''
        return system, user

    def detect_topic_language(self, text: str):
        if re.search(r'[\u4e00-\u9fff]', text):
            return {'prompt_name': 'Kínai', 'summary_name': 'Kínai', 'tts_code': 'zh'}

        lowered = f" {text.casefold()} "
        hungarian_markers = [' és ', ' hogy ', ' nem ', ' az ', ' egy ', ' mi ', ' mit ', ' miért ', ' legyen ', ' fontos ']
        if any(ch in lowered for ch in 'áéíóöőúüű') or any(marker in lowered for marker in hungarian_markers):
            return {'prompt_name': 'Magyar', 'summary_name': 'Magyar', 'tts_code': 'hu'}

        english_markers = [' the ', ' and ', ' why ', ' what ', ' should ', ' important ', ' is ', ' are ', ' in ']
        if any(marker in lowered for marker in english_markers):
            return {'prompt_name': 'Angol', 'summary_name': 'Angol', 'tts_code': 'en'}

        return {'prompt_name': 'Magyar', 'summary_name': 'Magyar', 'tts_code': 'hu'}

    def format_error(self, exc: Exception) -> str:
        message = str(exc).strip()
        if message:
            return message
        return f'{exc.__class__.__name__} (nincs részletes hibaüzenet)'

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
            [
                ffmpeg_path, '-y', '-f', 'concat', '-safe', '0',
                '-i', str(concat_list), '-c', 'copy', str(podcast_path),
            ],
            capture_output=True, text=True, encoding='utf-8', errors='ignore', check=False,
        )
        if proc.returncode != 0:
            stderr_text = (proc.stderr or '').strip()
            stderr_line = stderr_text.splitlines()[-1] if stderr_text else f'ffmpeg exit code {proc.returncode}'
            raise RuntimeError(stderr_line)

    async def generate_turn(self, session, advisor, round_index, round_label, conversation_history, language_context):
        message_events = self.message_events(session)
        own_history = self.format_message_list([evt for evt in message_events if evt.advisor_id == advisor.id], 'Még nem szóltál.')
        others_history = self.format_message_list([evt for evt in message_events if evt.advisor_id != advisor.id], 'Más még nem szólt.')
        previous_turn = self.immediate_previous_turn(advisor, message_events)
        turn_profile = self.choose_turn_profile(session, advisor, round_index, message_events)
        turn_speech_act = self.choose_turn_speech_act(session, advisor, round_index, message_events)
        turn_reply_mode = self.choose_turn_reply_mode(previous_turn)
        turn_temperature = min(1.1, max(0.35, self.settings.temperature + turn_profile['temperature_delta'] + turn_speech_act['temperature_delta'] + turn_reply_mode['temperature_delta']))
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
            response = await self.llm.chat(
                messages=messages,
                temperature=turn_temperature,
                max_tokens=turn_max_tokens,
            )
            return self.finalize_turn_text(response)
        except Exception:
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
            )
            if audio_path:
                rel = Path(audio_path).resolve().relative_to(Path(__file__).resolve().parent.parent)
                return await self.emit(session, 'audio_ready', advisor=advisor, meta={'event_id': event.id}, audio_url='/' + str(rel).replace('\\', '/'))
        except Exception as exc:
            await self.emit(session, 'warning', content=f"Piper hiba {advisor.name} hangjánál: {exc}")
        return None

    async def wait_for_client_continue(self, session, event_id: str | None):
        session.waiting_for_client = True
        session.waiting_event_id = event_id
        session.continue_event.clear()
        await self.emit(session, 'awaiting_continue', content='Várakozás a lejátszás végére…', meta={'event_id': event_id})
        await session.continue_event.wait()
        session.waiting_for_client = False
        session.waiting_event_id = None

    async def summarize(self, session, language_context):
        selected = [self.advisors[x] for x in session.advisor_ids]
        transcript = self.transcript_text(session)
        system = 'Egy szakértő vita-szintetizátor vagy. Csak érvénytelen JSON-t adj vissza.'
        user = f'''Téma: {session.topic}

Résztvevők:
{self.roster_text(selected)}

Átirat:
{transcript}

Készíts egy JSON objektumot ezzel a sémával:
{{
  "advisor_summaries": [
    {{"advisor": "név", "summary": "rövid bekezdés", "strongest_ideas": ["ötlet1", "ötlet2"]}}
  ],
  "overview": "1 rövid bekezdés",
  "consensus": ["..."],
  "disagreements": ["..."],
  "final_evaluations": ["..."],
  "recommended_next_steps": ["..."]
}}

Követelmények:
- Írj {language_context['summary_name']} nyelven.
- Légy konkret, ne generikus.
- Ragadd meg, mit minden tanácsadó val hangsúlyozott.
- Tartsd a strongest_ideas tömörnek, de konkrétnak.
- A final_evaluations-ben említsd meg, melyik nézőpont volt a legdöntéshozatalilag hasznosabb és miért.'''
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
        md = [f"# {self.settings.meeting_name}", '', f"Téma: {session.topic}", '']
        md.append('## Áttekintés')
        md.append(summary.get('overview', ''))
        md.append('')
        md.append('## Tanácsadónkénti összegzés')
        for item in summary.get('advisor_summaries', []):
            md.append(f"### {item.get('advisor', 'Ismeretlen')}")
            md.append(item.get('summary', ''))
            strongest = item.get('strongest_ideas', [])
            if strongest:
                md.append('Erős gondolatok:')
                for idea in strongest:
                    md.append(f"- {idea}")
            md.append('')
        for key, title in [('consensus', 'Konszenzus'), ('disagreements', 'Nézeteltérések'), ('final_evaluations', 'Végső értékelések'), ('recommended_next_steps', 'Javasolt lépések')]:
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
        self.tts_tasks = []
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
                    turn = await self.generate_turn(session, advisor, round_index, 'zárókör' if session.stop_requested else f"{round_index}. kör", conversation_history, language_context)
                    event = await self.emit(session, 'message', content=turn, advisor=advisor, meta={'round': round_index, 'closing': bool(session.stop_requested)})
                    audio_event = await self.synthesize_message_audio(session, event, language_context)
                    if audio_event:
                        await self.wait_for_client_continue(session, audio_event.meta.get('event_id'))
                    elif self.tts and self.tts.enabled:
                        await self.emit(session, 'warning', content=f'Nem készült hang {advisor.name} megszólalásához, ezért a vita továbblép.')
                    if session.stop_requested and session.stop_budget_remaining is not None:
                        session.stop_budget_remaining -= 1
                if stop_now:
                    break
            await self.emit(session, 'status', content='Összegzés készül...')
            summary = await self.summarize(session, language_context)
            export_warnings = await self.write_artifacts(session, summary)
            for warning in export_warnings:
                await self.emit(session, 'warning', content=warning)
            await self.emit(session, 'summary', content=summary.get('overview', ''), meta={**session.final_payload, 'summary': summary})
            session.status = 'completed'
            await self.emit(session, 'complete', content='A vita lezárult.', meta=session.final_payload)
        except Exception as exc:
            error_message = self.format_error(exc)
            error_log_path = self.write_error_log(session, exc)
            session.status = 'failed'
            session.final_payload = {'error': error_message, 'scores': session.scores, 'error_log': str(error_log_path.relative_to(Path(__file__).resolve().parent.parent))}
            await self.emit(session, 'warning', content=f'Hiba történt a vita közben: {error_message}. Részletek: {session.final_payload["error_log"]}')
            await self.emit(session, 'complete', content='A vita hibával leállt.', meta=session.final_payload)
