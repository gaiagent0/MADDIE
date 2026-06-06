import asyncio
import shutil
import uuid
from pathlib import Path

from .config import GENERATED_AUDIO_DIR

PIPER_VOICES = {
    'anna': 'E:/hu-voice-ai/models/piper/hu/hu_HU/anna/medium/hu_HU-anna-medium.onnx',
    'berta': 'E:/hu-voice-ai/models/piper/hu/hu_HU/berta/medium/hu_HU-berta-medium.onnx',
    'imre': 'E:/hu-voice-ai/models/piper/hu/hu_HU/imre/medium/hu_HU-imre-medium.onnx',
}

ADVISOR_VOICE_MAP = {
    'ai-engineer': 'imre',
    'artist': 'berta',
    'content-creator': 'berta',
    'anthropologist': 'imre',
    'product-manager': 'anna',
    'greek-philosopher': 'imre',
    'behavioral-economist': 'anna',
    'futurist': 'berta',
}


def _find_piper_executable() -> str:
    import sys
    venv_scripts = Path(sys.executable).parent
    piper_path = venv_scripts / 'piper.exe'
    if piper_path.exists():
        return str(piper_path)
    piper_in_path = shutil.which('piper')
    if piper_in_path:
        return piper_in_path
    raise RuntimeError('piper.exe nem talalhato. Telepitsd: pip install piper-tts')


class PiperTTSManager:
    """Piper TTS kezelo — magyar hangok generalasa."""

    def __init__(self, enabled: bool = True):
        self.enabled = enabled
        self.piper_exe = _find_piper_executable() if enabled else None

    def _get_voice_path(self, voice_name: str) -> str:
        if voice_name in PIPER_VOICES:
            path = PIPER_VOICES[voice_name]
            if Path(path).exists():
                return path
        fallback = PIPER_VOICES.get('anna', '')
        if fallback and Path(fallback).exists():
            return fallback
        return ''

    async def synthesize(self, text: str, advisor_id: str, prefix: str, **kwargs) -> str | None:
        if not self.enabled or not text.strip():
            return None

        # piper_voice override ha meg van adva
        piper_voice = kwargs.get('piper_voice', '')
        if piper_voice and piper_voice in PIPER_VOICES:
            voice_name = piper_voice
        else:
            voice_name = ADVISOR_VOICE_MAP.get(advisor_id, 'anna')

        model_path = self._get_voice_path(voice_name)
        if not model_path:
            print(f'Piper: modell nem talalhato ({voice_name})')
            return None

        req_id = str(uuid.uuid4())[:8]
        out_path = GENERATED_AUDIO_DIR / f'{prefix}-{advisor_id}-{req_id}.wav'

        try:
            proc = await asyncio.create_subprocess_exec(
                self.piper_exe,
                '-m', model_path,
                '-f', str(out_path),
                '--length-scale', '1.0',
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await asyncio.wait_for(
                proc.communicate(input=text.encode('utf-8')),
                timeout=60,
            )
            if proc.returncode == 0 and out_path.exists():
                return str(out_path)
            err_msg = stderr.decode('utf-8', errors='ignore')[:300]
            print(f'Piper hiba ({advisor_id}): {err_msg}')
            return None
        except asyncio.TimeoutError:
            print(f'Piper timeout ({advisor_id})')
            return None
        except Exception as exc:
            print(f'Piper kivétel ({advisor_id}): {exc}')
            return None

    async def stop(self):
        pass
