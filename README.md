# MADDIE

Multi-Agent Debate Decision Intelligence Engine

MADDIE egy helyben futó, nyílt modellre épülő döntéstámogató vitaalkalmazás. A felhasználó megad egy fontos kérdést, kiválaszt több tanácsadót, majd nem egyetlen választ kap, hanem szerepalapú, egymásra reagáló megszólalásokat, hangos lejátszással, pontozással és végső összegzéssel.

## NPU verzió (jelenlegi fő ág)

Ez a verzió **Foundry Local NPU + ONNX Pipe** fut, nem Ollama vagy llama.cpp.

- LLM: Foundry Local NPU (`http://localhost:5272/v1`)
- Modell: `qwen2.5-7b-instruct-qnn-npu:2`
- TTS: Piper (anna, berta, imre) — magyar ONNX modellek
- Runtime: `foundry-npu`, engine: `onnx-pipe`
- Port: `8082`

## Főbb fájlok

- `data/app_settings.json` — NPU konfiguráció
- `data/advisors.json` — 8 magyar nyelvű tanácsadó, rövid promptokkal
- `app/main.py` — FastAPI backend
- `app/debate_engine.py` — vita motor
- `app/llm_client.py` — Foundry NPU HTTP client
- `app/tts_manager.py` — Piper TTS manager

## Követelmények

- Windows 10/11
- Foundry Local NPU fut `http://localhost:5272/v1`
- Piper modellek: `E:/hu-voice-ai/models/piper/hu/hu_HU/`

## Gyors indítás

```powershell
cd C:\Users\istva\MADDIE
.\venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8082
```

Ezután nyisd meg: `http://127.0.0.1:8082`

## Konfiguráció

Fontos mezők a `data/app_settings.json`-ban:

- `llm_base_url`: `http://localhost:5272/v1`
- `llm_model`: `qwen2.5-7b-instruct-qnn-npu:2`
- `llm_api_key`: `foundry-local`
- `runtime`: `foundry-npu`
- `engine`: `onnx-pipe`
- `tts_enabled`: `true`
- `piper_model_base`: `E:/hu-voice-ai/models/piper/hu/hu_HU`

## Iranyítatlan ágak

- `npu-main-2026-06-07` — NPU verzió, jelenlegi fő fejlesztési ág
- `main` (remote) — régebbi állapot, nem tartalmazza az NPU változtatásokat

## Licenc

Projektspecifikus licenc hozzáadása múlhatik.
