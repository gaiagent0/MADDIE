import json
import re

import httpx


THINKING_TAG_RE = re.compile(r'<think>.*?</think>', re.IGNORECASE | re.DOTALL)
QUOTED_CANDIDATE_RE = re.compile(r'["\u201c](.{20,}?)["\u201d]', re.DOTALL)
JSON_FENCE_RE = re.compile(r'```(?:json)?\s*(\{.*?\})\s*```', re.IGNORECASE | re.DOTALL)


def _extract_json_candidate(text: str) -> str:
    cleaned = text.strip()
    if cleaned.startswith('```'):
        lines = cleaned.splitlines()[1:]
        if lines and lines[-1].strip().startswith('```'):
            lines = lines[:-1]
        cleaned = '\n'.join(lines).strip()
    if cleaned.startswith('{') and cleaned.endswith('}'):
        return cleaned
    start = cleaned.find('{')
    end = cleaned.rfind('}')
    if start != -1 and end != -1 and end > start:
        return cleaned[start:end+1]
    return cleaned


def _extract_valid_json_object(text: str) -> str:
    candidate = _extract_json_candidate(text)
    if candidate.startswith('{') and candidate.endswith('}'):
        try:
            json.loads(candidate)
            return candidate
        except json.JSONDecodeError:
            pass

    for start in range(len(text)):
        if text[start] != '{':
            continue
        depth = 0
        for end in range(start, len(text)):
            char = text[end]
            if char == '{':
                depth += 1
            elif char == '}':
                depth -= 1
                if depth == 0:
                    candidate = text[start:end + 1].strip()
                    try:
                        json.loads(candidate)
                        return candidate
                    except json.JSONDecodeError:
                        break
    return ''


def _repair_truncated_json(text: str) -> str:
    candidate = _extract_json_candidate(text)
    if not candidate:
        return ''

    working = candidate.rstrip()
    if not working.startswith('{'):
        return ''

    if working.endswith(':'):
        working += ' null'

    if working.endswith(','):
        working = working[:-1].rstrip()

    closers = []
    stack = []
    in_string = False
    escape = False

    for char in working:
        if escape:
            escape = False
            continue
        if char == '\\' and in_string:
            escape = True
            continue
        if char == '"':
            in_string = not in_string
            continue
        if in_string:
            continue
        if char == '{':
            stack.append('}')
        elif char == '[':
            stack.append(']')
        elif char in '}]' and stack and stack[-1] == char:
            stack.pop()

    if in_string:
        working += '"'

    working = working.rstrip()
    if working.endswith(':'):
        working += ' null'
    elif working.endswith(','):
        working = working[:-1].rstrip()

    while stack:
        closer = stack.pop()
        if working.endswith(':'):
            working += ' null'
        elif working.endswith(','):
            working = working[:-1].rstrip()
        working += closer

    try:
        json.loads(working)
        return working
    except json.JSONDecodeError:
        return ''


def _looks_like_json_fragment(text: str) -> bool:
    stripped = (text or '').strip()
    if not stripped:
        return False
    if not stripped.startswith('{'):
        return False
    if _extract_valid_json_object(stripped):
        return False
    return True


def _flatten_message_field(value) -> str:
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = []
        for item in value:
            if isinstance(item, str):
                parts.append(item)
                continue
            if isinstance(item, dict) and isinstance(item.get('text'), str):
                parts.append(item['text'])
        return ''.join(parts)
    return ''


def _visible_message_content(message: dict) -> str:
    content = _flatten_message_field(message.get('content'))
    content = THINKING_TAG_RE.sub('', content)
    return content.strip()


def _reasoning_message_content(message: dict) -> str:
    return _flatten_message_field(message.get('reasoning_content')).strip()


def _looks_like_meta_text(text: str) -> bool:
    lowered = text.strip().casefold()
    meta_markers = (
        'thinking process',
        'here is a thinking process',
        'analyze user input',
        'analyze the request',
        'check constraints',
        'constraints met',
        'final output generation',
        'output generation',
        'draft construction',
        'drafting the response',
        'self-correction',
        'the user wants me',
        'my response should',
        'persona:',
        'task requirements',
        'final check',
        'all constraints met',
    )
    return any(marker in lowered for marker in meta_markers)


def _clean_reasoning_candidate(text: str) -> str:
    cleaned = THINKING_TAG_RE.sub('', text).strip()
    cleaned = cleaned.strip('`')
    cleaned = cleaned.strip('"\u201c\u201d')
    cleaned = ' '.join(part.strip() for part in cleaned.splitlines() if part.strip())
    return cleaned.strip()


def _is_spoken_answer_candidate(text: str) -> bool:
    candidate = _clean_reasoning_candidate(text)
    if not candidate:
        return False
    if _looks_like_meta_text(candidate):
        return False
    return True


def _extract_answer_from_reasoning(reasoning: str) -> str:
    if not reasoning:
        return ''

    json_candidate = _extract_valid_json_object(reasoning)
    if json_candidate:
        return json_candidate

    json_blocks = JSON_FENCE_RE.findall(reasoning)
    for block in reversed(json_blocks):
        candidate = _extract_valid_json_object(block)
        if candidate:
            return candidate

    candidates = []
    for match in QUOTED_CANDIDATE_RE.findall(reasoning):
        candidate = _clean_reasoning_candidate(match)
        if _is_spoken_answer_candidate(candidate):
            candidates.append(candidate)

    lines = reasoning.splitlines()
    keyword_markers = (
        'tighter version',
        'draft',
        'final polish',
        'final output',
        'output generation',
        'mental refinement',
    )
    stop_markers = (
        'check constraints',
        'self-correction',
        'final check',
        'constraints met',
        'all constraints met',
        'done.',
        'proceeds.',
        'ready.',
    )
    collect = False
    buffer = []

    for raw_line in lines:
        line = raw_line.strip()
        normalized = line.strip('-* ').casefold()

        if collect:
            if not line or re.match(r'^\d+\.', normalized) or any(marker in normalized for marker in stop_markers):
                candidate = _clean_reasoning_candidate(' '.join(buffer))
                if _is_spoken_answer_candidate(candidate):
                    candidates.append(candidate)
                buffer = []
                collect = False
            else:
                buffer.append(line)
                continue

        if any(marker in normalized for marker in keyword_markers):
            if ':' in line:
                trailing = _clean_reasoning_candidate(line.split(':', 1)[1])
                if _is_spoken_answer_candidate(trailing):
                    candidates.append(trailing)
                    continue
            collect = True

    if buffer:
        candidate = _clean_reasoning_candidate(' '.join(buffer))
        if _is_spoken_answer_candidate(candidate):
            candidates.append(candidate)

    for candidate in reversed(candidates):
        if len(candidate) >= 20:
            return candidate
    return ''


def _merge_continuation(prefix: str, suffix: str) -> str:
    if not prefix:
        return suffix
    if not suffix:
        return prefix
    if suffix.startswith(prefix):
        return suffix

    overlap = min(len(prefix), len(suffix))
    for size in range(overlap, 0, -1):
        if prefix.endswith(suffix[:size]):
            return prefix + suffix[size:]
    return prefix + suffix


class LLMClient:
    """LiteLLM proxy kliens — OpenAI-kompatibilis API."""

    def __init__(self, base_url: str, model: str, api_key: str = '', timeout_seconds: int = 600):
        self.base_url = base_url.rstrip('/')
        self.model = model
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

    def _headers(self) -> dict:
        headers = {'Content-Type': 'application/json'}
        if self.api_key:
            headers['Authorization'] = f'Bearer {self.api_key}'
        return headers

    async def _chat_completion(self, messages, temperature: float, max_tokens: int):
        payload = {
            'model': self.model,
            'messages': messages,
            'temperature': temperature,
            'max_tokens': max_tokens,
            'stream': False,
        }
        async with httpx.AsyncClient(timeout=httpx.Timeout(self.timeout_seconds, connect=30.0)) as client:
            r = await client.post(
                f'{self.base_url}/chat/completions',
                json=payload,
                headers=self._headers(),
            )
            r.raise_for_status()
            return r.json()

    async def list_models(self):
        async with httpx.AsyncClient(timeout=httpx.Timeout(30, connect=10.0)) as client:
            r = await client.get(f'{self.base_url}/models', headers=self._headers())
            r.raise_for_status()
            return r.json()

    async def chat(self, messages, temperature: float, max_tokens: int) -> str:
        """Chat continuation loop — támogatja a Qwen <think> blokkot és a truncation kezelést."""
        current_messages = list(messages)
        parts = []
        token_budget = max_tokens
        saw_reasoning_only = False
        reasoning_candidates = []

        for _ in range(4):
            data = await self._chat_completion(current_messages, temperature=temperature, max_tokens=token_budget)
            choice = data['choices'][0]
            msg = choice['message']
            content = msg.get('content', '') or ''

            # Qwen <think> blokk kezelése
            if '<think>' in content:
                after_think = content.split('</think>', 1)
                if len(after_think) > 1 and after_think[1].strip():
                    content = after_think[1].strip()
                else:
                    content = THINKING_TAG_RE.sub('', content).strip()

            # Reasoning content fallback (DeepSeek R1)
            if not content:
                reasoning = msg.get('reasoning_content', '')
                if reasoning:
                    saw_reasoning_only = True
                    reasoning_candidates.append(reasoning)
                    content = reasoning.strip()

            if content:
                parts.append(content)

            finish_reason = choice.get('finish_reason', '')

            # Ha van content és nem length truncation, kész
            if parts and finish_reason != 'length':
                break

            # Ha reasoning csak volt, próbáljuk meg rescue-szel
            if not parts and saw_reasoning_only:
                break

            # Ha length truncation, continuation kell
            if finish_reason == 'length' and parts:
                partial = ''.join(parts)
                # JSON fragment ellenőrzés
                if _looks_like_json_fragment(partial):
                    break
                # Küldjük tovább a continuation-t
                current_messages = [
                    *messages,
                    {'role': 'assistant', 'content': partial},
                    {
                        'role': 'user',
                        'content': 'Folytasd pontosan onnan, ahol abbahagytad. Csak a folytatást add meg, ne ismételd az eddigi válaszodat.',
                    },
                ]
                # Növeljük a token budget-et
                if token_budget < 512:
                    token_budget = 512
                continue

            if finish_reason != 'length':
                break

        # Rescue: ha csak reasoning volt, próbáljuk meg kicsomagolni
        if not parts and saw_reasoning_only:
            for rc in reversed(reasoning_candidates):
                extracted = _extract_answer_from_reasoning(rc)
                if extracted and len(extracted) >= 20:
                    return extracted

        return ''.join(parts).strip()

    async def chat_json(self, messages, temperature: float, max_tokens: int):
        """JSON válasz — chat + parse."""
        text = await self.chat(messages, temperature=temperature, max_tokens=max_tokens)
        cleaned = _extract_json_candidate(text)
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            repaired_locally = _repair_truncated_json(cleaned)
            if repaired_locally:
                return json.loads(repaired_locally)

            repair_messages = [
                {
                    'role': 'system',
                    'content': 'You repair malformed JSON. Return only valid JSON matching the original intended structure. Do not add commentary.',
                },
                {
                    'role': 'user',
                    'content': f'Make this valid JSON and preserve the content as much as possible:\n\n{cleaned}',
                },
            ]
            repaired = await self.chat(repair_messages, temperature=0.0, max_tokens=max_tokens)
            return json.loads(_extract_json_candidate(repaired))
