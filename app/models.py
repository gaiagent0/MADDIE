from typing import Literal, Optional
from pydantic import BaseModel, Field


class Advisor(BaseModel):
    id: str
    name: str
    title: str
    description: str
    avatar: str
    accent_color: str
    llm_prompt: str
    piper_voice: str = ''
    enabled: bool = True
    emoji: str = ''


class AppSettings(BaseModel):
    llm_base_url: str = 'http://localhost:11434/v1'
    llm_model: str = 'qwen2.5:14b'
    llm_api_key: str = 'ollama'
    request_timeout_seconds: int = 600
    temperature: float = 0.7
    summary_temperature: float = 0.4
    max_tokens_per_turn: int = 400
    opening_rounds: int = 2
    closure_extra_turns: int = 2
    tts_enabled: bool = True
    piper_model_base: str = 'E:/hu-voice-ai/models/piper/hu/hu_HU'
    meeting_name: str = 'MADDIE — Tanácsadói kör'


class SettingsPayload(BaseModel):
    settings: AppSettings
    advisors: list[Advisor]


class DebateStartRequest(BaseModel):
    topic: str = Field(min_length=3)
    advisor_ids: list[str] = Field(min_length=1)


class VoteRequest(BaseModel):
    advisor_id: str


class ContinueRequest(BaseModel):
    event_id: str | None = None


class DebateEvent(BaseModel):
    id: str
    type: str
    timestamp: float
    advisor_id: Optional[str] = None
    advisor_name: Optional[str] = None
    content: Optional[str] = None
    audio_url: Optional[str] = None
    meta: dict = Field(default_factory=dict)
