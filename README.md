# MADDIE — Multi-Agent Debate Decision Intelligence Engine

**Nyelv:**
- A projekt kódbázisa és a működő webes felülete **angol nyelven** van (kivétel a tanácsadói szövegek)
- A jövőbeli tervek között szerepel a **teljes magyar nyelvű felület** beépítése is
- COMING SOON: SQLite videó megosztás; multi-user support; általános SaaS fejlesztés

Egy **multi-agent AI vita platform**, amelyben különböző szerepkörű AI tanácsadók strukturált vitát folytatnak egy témáról, és a végén összegzést, exportot és akcentált hangot generálnak.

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
│                   Foundry Local NPU      Piper TTS      │
│                   (port 5272, QNN)    (magyar hangok)   │
│                   qwen2.5-7b-qnn                        │
└─────────────────────────────────────────────────────────┘
```

**⚠️ LLM backend: Foundry Local NPU only** — LiteLLM eltávolítva. Ollama/OpenRouter fallback nem aktív.

## Funkciók

- **8 magyar tanácsadó** — AI-mérnök, Művész, Tartalomkészítő, Antropológus, Termékmenedzser, Ókori görög filozófus, Viselkedési közgazdász, Jövőkutató
- **Foundry Local NPU** — qwen2.5-7b-instruct-qnn-npu:2 (Snapdragon X Elite QNN backend)
- **Piper TTS** — magyar hangok (anna, berta, imre) minden tanácsadóhoz
- **Valós-time vita** — SSE streaming a frontend-re
- **Export** — transcript.txt, summary.md, podcast.wav
- **Szavazás** — kattintással pontozható a tanácsadók válasza
- **Dark theme UI** — modern, reszponzív design

## Telepítés

### Előfeltételek

- Python 3.11+
- [Foundry Local](https://microsoft.github.io/ai-toolkit/) NPU backend (Snapdragon X Elite, port 5272)
- [Piper TTS](https://github.com/rhasspy/piper) magyar hangokkal

### 1. Repo klónozása

```bash
git clone https://github.com/gaiagent0/MADDIE.git
cd MADDIE
```

### 2. Virtuális környezet

```bash
python -m venv venv
venv\Scripts\activate     # Windows
```

### 3. Függőségek

```bash
pip install -r requirements.txt
```

### 4. Piper TTS magyar hangok

```
Hangfájlok: E:\hu-voice-ai\models\piper\hu\hu_HU\{anna,berta,imre}\medium\
```

### 5. Foundry Local NPU indítása (kötelező előbb!)

```powershell
cd C:\AI\apps\Foundry
.\start-foundry.ps1
# Várd meg: "[Foundry] Kesz" üzenetet a konzolon
# http://localhost:5272
```

### 6. MADDIE indítása

```powershell
cd MADDIE
.\run.ps1
```

Megnyitás: **http://127.0.0.1:8082**

## LLMClient retry logika

- 3x retry: 15s / 30s / 45s backoff
- Foundry Local :5272 a kizárólagos backend

## Konfiguráció

| Beállítás | Leírás | Alapértelmezett |
|---|---|---|
| `llm_base_url` | LLM proxy URL | `http://localhost:5272/v1` |
| `llm_model` | Modell név | `qwen2.5-7b-instruct-qnn-npu:2` |
| `temperature` | Kreativitás (0.0-1.0) | `0.7` |
| `max_tokens_per_turn` | Max token / forduló | `400` |
| `piper_model_base` | Piper hangfájlok útja | `E:/hu-voice-ai/models/piper/hu/hu_HU` |
| `tts_enabled` | TTS engedélyezve | `true` |

## API Endpoints

| Endpoint | Módszer | Leírás |
|---|---|---|
| `/` | GET | Frontend |
| `/api/settings` | GET/POST | Beállítások lekérése/mentése |
| `/api/debates` | POST | Vita indítása |
| `/api/debates/{id}` | GET | Vita állapota |
| `/api/debates/{id}/stream` | GET | SSE stream |
| `/api/debates/{id}/vote` | POST | Szavazás |
| `/api/debates/{id}/continue` | POST | Továbbhang (TTS után) |
| `/api/debates/{id}/stop` | POST | Vita lezárása |

## Tanácsadók

| ID | Név | Szerep | Hang |
|---|---|---|---|
| `ai-engineer` | AI-mérnök | Technikai szempont | imre |
| `artist` | Művész | Kreatív szempont | berta |
| `content-creator` | Tartalomkészítő | Kommunikáció | berta |
| `anthropologist` | Antropológus | Kulturális szempont | imre |
| `product-manager` | Termékmenedzser | Üzleti szempont | anna |
| `greek-philosopher` | Ókori görög filozófus | Etikai szempont | imre |
| `behavioral-economist` | Viselkedési közgazdász | Pszichológiai szempont | anna |
| `futurist` | Jövőkutató | Trendek, jövő | berta |

## Projekt struktúra

```
MADDIE/
├── app/
│   ├── main.py              # FastAPI szerver
│   ├── llm_client.py        # LLM kliens (httpx, 3x retry)
│   ├── debate_engine.py     # Vita logika
│   ├── tts_manager.py       # Piper TTS kezelő
│   ├── models.py            # Pydantic modellek
│   ├── state.py             # Session registry
│   ├── config.py            # Konfiguráció
│   └── static/              # Frontend (HTML/JS/CSS + avatars)
├── run.ps1                  # Indítás (start-foundry.ps1 után)
├── start-foundry.ps1        # Foundry Local NPU előkészítő
├── requirements.txt
└── README.md
```

## License

MIT License

---

**Platform:** Snapdragon X Elite (Windows 11 ARM64, vivo2)  
**Készült:** 2026-06-05 | **Utoljára frissítve:** 2026-06-26
