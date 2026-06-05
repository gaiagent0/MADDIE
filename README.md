# MADDIE — Multi-Agent Debate Decision Intelligence Engine

**Nyelv:**
- A projekt kódbázisa és a Működő webes felülete **angol nyelven** van (kivétel a tanácsadói szövegek)
- A jövőbeli tervek között szerepel a **teljes magyar nyelvű felület** beépítése is, de jelenleg kevertnyelvű (angol-magyar) a rendszer.
- A COMING SOON feature-ök között: SQLite videó megosztás;
- A VÁRHATÓ funkciók: multi-user support, általános SaaS-sá fejlesztés (SaaS = MADDIE AS A SERVICE)

Egy **multi-agent AI vita platform**, amelyben különböző szerepkörű AI tanácsadók strukturált vitát folytatnak egy témáról, és a végén összegzést, exportot és akét generálnak.

![MADDIE Screenshot](docs/screenshot.png)

## Architektúra

```
┌─────────────────────────────────────────────────────────┐
│  MADDIE                                                 │
│                                                         │
│  Frontend (HTML/JS/CSS)  ← SSE stream →  FastAPI       │
│       │                                    │            │
│       ▼                                    ▼            │
│  Advisor Grid                    DebateEngine           │
│  Model Selector                       │                 │
│  Vote System                          ▼                 │
│                               LLMClient (httpx)         │
│                                    │                    │
│                          ┌─────────┴──────────┐         │
│                          ▼                    ▼         │
│                   LiteLLM Proxy      Piper TTS          │
│                   (port 4001)       (magyar hangok)      │
│                          │                               │
│              ┌───────────┼───────────┐                   │
│              ▼           ▼           ▼                   │
│          Foundry NPU   Ollama    OpenRouter             │
│          (QNN/HTP)    (CPU)      (Cloud)                │
└─────────────────────────────────────────────────────────┘
```

## Funkciók

- **8 magyar tanácsadó** — AI-mérnök, Művész, Tartalomkészítő, Antropológus, Termékmenedzser, Ókori görög filozófus, Viselkedési közgazdász, Jövőkutató
- **LiteLLM modellválasztás** — bármilyen OpenAI-kompatibilis modell választható (Ollama, Foundry NPU, OpenRouter, stb.)
- **Piper TTS** — magyar hangok (anna, berta, imre) minden tanácsadóhoz
- **Valós-time vita** — SSE streaming a frontend-re
- **Export** — transcript.txt, summary.md, podcast.wav
- **Szavazás** — kattintással pontozható a tanácsadók válasza
- **Dark theme UI** — modern, reszponzív design

## Telepítés

### Előfeltételek

- Python 3.11+
- [Ollama](https://ollama.com/) (CPU modellhez) vagy [Foundry Local](https://microsoft.github.io/ai-toolkit/) (NPU modellhez)
- [Piper TTS](https://github.com/rhasspy/piper) magyar hangokkal

### 1. Repo klónozása

```bash
git clone https://github.com/gaiagent0/MADDIE.git
cd MADDIE
```

### 2. Virtuális környezet

```bash
python -m venv venv
source venv/bin/activate  # Linux/Mac
# vagy
venv\Scripts\activate     # Windows
```

### 3. Függőségek

```bash
pip install -r requirements.txt
```

### 4. Piper TTS magyar hangok

Töltsd le a magyar Piper hangokat:

```bash
# Windows
pip install piper-tts
# Hangfájlok: E:\hu-voice-ai\models\piper\hu\hu_HU\{anna,berta,imre}\medium\
```

### 5. LLM backend beállítása

**Ollama (CPU):**
```bash
ollama pull qwen2.5:14b
ollama serve  # http://localhost:11434
```

**Foundry Local (NPU — Snapdragon X Elite):**
```powershell
cd C:\AI\apps\Foundry
.\start-foundry.ps1  # http://localhost:5272
```

**LiteLLM Proxy (multi-provider):**
```powershell
cd C:\AI\apps\litellm-win
.\start.ps1  # http://localhost:4001
```

### 6. Indítás

```bash
cd app
uvicorn main:app --host 127.0.0.1 --port 8082
```

Megnyitás: **http://127.0.0.1:8082**

## Konfiguráció

A Beállítások menüben (⚙️) konfigurálható:

| Beállítás | Leírás | Alapértelmezett |
|---|---|---|
| `llm_base_url` | LLM proxy URL | `http://localhost:11434/v1` |
| `llm_model` | Modell név | `qwen2.5:14b` |
| `llm_api_key` | API key (ha szükséges) | `ollama` |
| `temperature` | Kreativitás (0.0-1.0) | `0.7` |
| `max_tokens_per_turn` | Max token / forduló | `400` |
| `piper_model_base` | Piper hangfájlok útja | `E:/hu-voice-ai/models/piper/hu/hu_HU` |
| `tts_enabled` | TTS engedélyezve | `true` |

## API Endpoints

| Endpoint | Módszer | Leírás |
|---|---|---|
| `/` | GET | Frontend |
| `/api/settings` | GET/POST | Beállítások lekérése/mentése |
| `/api/models` | GET | Elérhető modellek listája (LiteLLM) |
| `/api/debates` | POST | Vita indítása |
| `/api/debates/{id}` | GET | Vita állapota |
| `/api/debates/{id}/stream` | GET | SSE stream |
| `/api/debates/{id}/vote` | POST | Szavazás |
| `/api/debates/{id}/continue` | POST | Továbbhang (TTS után) |
| `/api/debates/{id}/stop` | POST | Vita lezárása |

## Tanácsadók

| ID | Név | Szerep | Hang | Emoji |
|---|---|---|---|---|
| `ai-engineer` | AI-mérnök | Technikai szempont | imre | 🤖 |
| `artist` | Művész | Kreatív szempont | berta | 🎨 |
| `content-creator` | Tartalomkészítő | Kommunikáció | berta | 📝 |
| `anthropologist` | Antropológus | Kulturális szempont | imre | 🌍 |
| `product-manager` | Termékmenedzser | Üzleti szempont | anna | 📊 |
| `greek-philosopher` | Ókori görög filozófus | Etikai szempont | imre | 🏛️ |
| `behavioral-economist` | Viselkedési közgazdász | Pszichológiai szempont | anna | 🧠 |
| `futurist` | Jövőkutató | Trendek, jövő | berta | 🔮 |

## Projekt struktúra

```
MADDIE/
├── app/
│   ├── main.py              # FastAPI szerver
│   ├── llm_client.py        # LLM kliens (httpx)
│   ├── debate_engine.py     # Vita logika
│   ├── tts_manager.py       # Piper TTS kezelő
│   ├── models.py            # Pydantic modellek
│   ├── state.py             # Session registry
│   ├── config.py            # Konfiguráció
│   ├── static/
│   │   ├── index.html       # Frontend
│   │   ├── app.js           # JavaScript
│   │   ├── styles.css       # CSS
│   │   └── avatars/         # SVG avatarok
│   ├── data/                # Runtime adatok (gitignored)
│   └── generated/           # Export fájlok (gitignored)
├── docs/                    # Dokumentáció
├── logs/                    # Log fájlok (gitignored)
├── requirements.txt
├── .gitignore
└── README.md
```

## License

MIT License — szabadon használható, módosítható, terjeszthető.

---

**Készült:** 2026-06-05
**Fejlesztő:** OWL / gaiagent0
