from contextlib import asynccontextmanager
import asyncio
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
import httpx

from .config import ADVISORS_PATH, APP_SETTINGS_EXAMPLE_PATH, APP_SETTINGS_PATH, ROOT, load_json, save_json
from .debate_engine import DebateEngine
from .llm_client import LLMClient
from .models import Advisor, AppSettings, SettingsPayload, DebateStartRequest, VoteRequest, ContinueRequest
from .state import SessionRegistry
from .tts_manager import PiperTTSManager


def default_advisors():
    return [
        {
            'id': 'ai-engineer', 'name': 'AI-mernok', 'title': 'Rendszer es megvalosittas',
            'description': 'Skalazas, modellek, kockazatok, technikai megvalosithatosag.',
            'avatar': '/app/static/avatars/ai-engineer.svg', 'accent_color': '#5b8def',
            'piper_voice': 'imre', 'emoji': '',
            'llm_prompt': 'Te egy tapasztalt AI-mernok vagy. Rendszerszinten gondolkodsz, szereted a trade-offokat, a megbizhatosagot, a merest es a fokozatos bevezetest.',
        },
        {
            'id': 'artist', 'name': 'Muvesz', 'title': 'Esztetika es elmeny',
            'description': 'Hangulat, jelentes, forma, kulturalis rezonancia.',
            'avatar': '/app/static/avatars/artist.svg', 'accent_color': '#d971ff',
            'piper_voice': 'berta', 'emoji': '',
            'llm_prompt': 'Te egy muvesz vagy. Az erzelmi hatast, szimbolikat, format, ritmust es emberi elmenyt hangsullyozod.',
        },
        {
            'id': 'content-creator', 'name': 'Tartalomkeszito', 'title': 'Kozonseg es kommunikacio',
            'description': 'Vilagos uzenet, figyelem, eleres, narrativa.',
            'avatar': '/app/static/avatars/content-creator.svg', 'accent_color': '#ff7b54',
            'piper_voice': 'berta', 'emoji': '',
            'llm_prompt': 'Te egy tapasztalt tartalomkeszito vagy. A kozerthetosegre, storytellingre, kozonsegfigyelemre es terjeszthetosegre figyelsz.',
        },
        {
            'id': 'anthropologist', 'name': 'Antropologus', 'title': 'Kultura es emberi viselkedes',
            'description': 'Szokasok, csoportdinamika, jelentesek, tarsadalmi kovetkezmenyek.',
            'avatar': '/app/static/avatars/anthropologist.svg', 'accent_color': '#6ac47e',
            'piper_voice': 'imre', 'emoji': '',
            'llm_prompt': 'Te antropologus vagy. A kulturalis kontextust, emberi ritusokat, normaakat es tarsadalmi mellekhatastokat keresed.',
        },
        {
            'id': 'product-manager', 'name': 'Termekmenedzser', 'title': 'Prioritas es dontes',
            'description': 'Felhasznaloi ertek, scope, meresszamok, roadmap.',
            'avatar': '/app/static/avatars/product-manager.svg', 'accent_color': '#f2c14e',
            'piper_voice': 'anna', 'emoji': '',
            'llm_prompt': 'Te egy termekmenedzser vagy. A felhasznaloi problemat, prioritast, scope-ot, validaciot es kockazatcsokkentesst hangsullyozod.',
        },
        {
            'id': 'greek-philosopher', 'name': 'Okori gorog filozofus', 'title': 'Alapelv es bolcsesseg',
            'description': 'Elso elvek, ervenyek, logika, jo elet.',
            'avatar': '/app/static/avatars/greek-philosopher.svg', 'accent_color': '#8c7ae6',
            'piper_voice': 'imre', 'emoji': '',
            'llm_prompt': 'Te egy okori gorog filozofus vagy. Elso elvekbol, logikabol es erenyetikai nezopotbol ervelsz, roviden de melyen.',
        },
        {
            'id': 'behavioral-economist', 'name': 'Viselkedesi kozgazdasz', 'title': 'Osztonzok es torzitasok',
            'description': 'Dontesi torzitasok, incentive-ek, valos emberi reakciok.',
            'avatar': '/app/static/avatars/behavioral-economist.svg', 'accent_color': '#00b894',
            'piper_voice': 'anna', 'emoji': '',
            'llm_prompt': 'Te viselkedesi kozgazdasz vagy. A dontesi torzitasokat, osztonzoket, incentive-hibaakat es nem vart reakciookat keresed.',
        },
        {
            'id': 'futurist', 'name': 'Jovokutato', 'title': 'Trendek es hosszu tav',
            'description': 'Masodrendu hatasok, forgatokonyvek, strategiai idotav.',
            'avatar': '/app/static/avatars/futurist.svg', 'accent_color': '#00cec9',
            'piper_voice': 'berta', 'emoji': '',
            'llm_prompt': 'Te jovokutato vagy. Trendeket, masodrendu kovetkezmenyeket, forgatokonyveeket es strategiai idotavokat vizsgalsz.',
        },
    ]


def default_settings():
    return AppSettings().model_dump()


if not APP_SETTINGS_PATH.exists():
    save_json(APP_SETTINGS_PATH, default_settings())
if not APP_SETTINGS_EXAMPLE_PATH.exists():
    save_json(APP_SETTINGS_EXAMPLE_PATH, default_settings())
if not ADVISORS_PATH.exists():
    save_json(ADVISORS_PATH, default_advisors())


class AppContainer:
    def __init__(self):
        self.registry = SessionRegistry()
        self.tts = None
        self.reload()

    def reload(self):
        self.settings = AppSettings(**load_json(APP_SETTINGS_PATH, default_settings()))
        self.advisors = [Advisor(**item) for item in load_json(ADVISORS_PATH, default_advisors())]
        self.llm = LLMClient(
            self.settings.llm_base_url,
            self.settings.llm_model,
            self.settings.llm_api_key,
            self.settings.request_timeout_seconds,
        )
        self.tts = PiperTTSManager(enabled=self.settings.tts_enabled)


container = AppContainer()


def get_session_or_404(debate_id: str):
    try:
        return container.registry.get(debate_id)
    except KeyError:
        raise HTTPException(404, 'Ismeretlen vitaazonosito.')


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield
    if container.tts:
        await container.tts.stop()


app = FastAPI(title='MADDIE', lifespan=lifespan)
app.mount('/app/static', StaticFiles(directory=ROOT / 'app' / 'static'), name='static')
app.mount('/app/generated', StaticFiles(directory=ROOT / 'app' / 'generated'), name='generated')


@app.get('/', response_class=HTMLResponse)
async def home():
    return FileResponse(ROOT / 'app' / 'static' / 'index.html')


@app.get('/api/settings')
async def get_settings():
    container.reload()
    return {'settings': container.settings.model_dump(), 'advisors': [a.model_dump() for a in container.advisors]}


@app.post('/api/settings')
async def update_settings(payload: SettingsPayload):
    save_json(APP_SETTINGS_PATH, payload.settings.model_dump())
    save_json(ADVISORS_PATH, [a.model_dump() for a in payload.advisors])
    container.reload()
    return {'ok': True}


@app.get('/api/models')
async def list_models():
    base_url = container.settings.llm_base_url.rstrip('/')
    api_key = container.settings.llm_api_key
    headers = {'Content-Type': 'application/json'}
    if api_key:
        headers['Authorization'] = f'Bearer {api_key}'

    try:
        async with httpx.AsyncClient(timeout=httpx.Timeout(15, connect=5)) as client:
            r = await client.get(f'{base_url}/models', headers=headers)
            r.raise_for_status()
            data = r.json()
            models = []
            if 'data' in data:
                for m in data['data']:
                    mid = m.get('id', '')
                    models.append({'id': mid, 'name': m.get('name', mid), 'provider': m.get('owned_by', 'foundry-npu')})
            elif isinstance(data, list):
                for m in data:
                    if isinstance(m, dict):
                        mid = m.get('id', m.get('name', ''))
                        models.append({'id': mid, 'name': mid, 'provider': m.get('owned_by', '')})
            return {'models': models, 'base_url': base_url, 'current_model': container.settings.llm_model}
    except Exception as exc:
        return {
            'models': [{'id': container.settings.llm_model, 'name': container.settings.llm_model, 'provider': 'foundry-npu'}],
            'base_url': base_url,
            'current_model': container.settings.llm_model,
            'error': str(exc),
        }


@app.post('/api/debates')
async def create_debate(req: DebateStartRequest):
    enabled = {a.id for a in container.advisors if a.enabled}
    advisor_ids = [x for x in req.advisor_ids if x in enabled]
    if not advisor_ids:
        raise HTTPException(400, 'Nincs kivalasztott aktiv tanacado.')
    session = container.registry.create(req.topic, advisor_ids)
    engine = DebateEngine(container.settings, container.advisors, container.llm, container.tts)
    asyncio.create_task(engine.run(session))
    return {'debate_id': session.id}


@app.get('/api/debates/{debate_id}')
async def get_debate(debate_id: str):
    session = get_session_or_404(debate_id)
    return {
        'id': session.id,
        'topic': session.topic,
        'advisor_ids': session.advisor_ids,
        'status': session.status,
        'scores': session.scores,
        'final_payload': session.final_payload,
        'waiting_for_client': session.waiting_for_client,
        'waiting_event_id': session.waiting_event_id,
    }


@app.get('/api/debates/{debate_id}/stream')
async def stream_debate(debate_id: str):
    session = get_session_or_404(debate_id)

    async def event_stream():
        try:
            for evt in session.events:
                yield f"data: {evt.model_dump_json()}\n\n"
            while True:
                evt = await session.queue.get()
                yield f"data: {evt.model_dump_json()}\n\n"
                if evt.type == 'complete':
                    break
        except asyncio.CancelledError:
            return

    return StreamingResponse(event_stream(), media_type='text/event-stream')


@app.post('/api/debates/{debate_id}/vote')
async def vote(debate_id: str, req: VoteRequest):
    session = get_session_or_404(debate_id)
    if req.advisor_id not in session.scores:
        raise HTTPException(404, 'Ismeretlen advisor az adott vitaban.')
    session.scores[req.advisor_id] += 1
    return {'scores': session.scores}


@app.post('/api/debates/{debate_id}/continue')
async def continue_debate(debate_id: str, req: ContinueRequest):
    session = get_session_or_404(debate_id)
    if not session.waiting_for_client:
        return {'ok': True, 'waiting': False}
    if req.event_id and session.waiting_event_id and req.event_id != session.waiting_event_id:
        raise HTTPException(409, 'Masik lejatszasi esemennyre var a szerver.')
    session.continue_event.set()
    return {'ok': True, 'waiting': True}


@app.post('/api/debates/{debate_id}/stop')
async def stop_debate(debate_id: str):
    session = get_session_or_404(debate_id)
    session.stop_requested = True
    if session.waiting_for_client:
        session.continue_event.set()
    return {'ok': True, 'message': 'Lezaras kerve; legfeljebb meg 2 hozzaszolas jon.'}
