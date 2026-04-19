"""
llm_client.py — OpenRouter client with automatic model rotation.

Rotates through FREE_MODELS so you never hit the 200 req/day cap
on any single model. Falls back to the next model on rate limit errors.
"""
import time
import json
import logging
import itertools
import requests
from config import OPENROUTER_API_KEY, OPENROUTER_BASE_URL, FREE_MODELS

logger = logging.getLogger(__name__)

# Cycle infinitely through free models
_model_cycle = itertools.cycle(FREE_MODELS)
_current_model = next(_model_cycle)


def _next_model():
    global _current_model
    _current_model = next(_model_cycle)
    logger.info(f"[LLM] Rotating to model: {_current_model}")
    return _current_model


def chat(messages: list, system: str = None, temperature: float = 0.2,
         max_tokens: int = 2048, retries: int = 3) -> str:
    """
    Send a chat request to OpenRouter. Returns the assistant's reply as a string.
    Automatically rotates models on rate limit (429) or server errors.
    """
    if system:
        messages = [{"role": "system", "content": system}] + messages

    for attempt in range(retries):
        model = _current_model
        try:
            resp = requests.post(
                f"{OPENROUTER_BASE_URL}/chat/completions",
                headers={
                    "Authorization": f"Bearer {OPENROUTER_API_KEY}",
                    "HTTP-Referer": "https://github.com/job-autoapply",
                    "X-Title": "Job AutoApply Agent",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                },
                timeout=60,
            )

            if resp.status_code == 429:
                logger.warning(f"[LLM] Rate limit on {model}, rotating...")
                _next_model()
                time.sleep(2)
                continue

            if resp.status_code >= 500:
                logger.warning(f"[LLM] Server error {resp.status_code} on {model}, rotating...")
                _next_model()
                time.sleep(3)
                continue

            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            logger.debug(f"[LLM] {model} responded ({len(content)} chars)")
            return content

        except requests.exceptions.Timeout:
            logger.warning(f"[LLM] Timeout on {model}, rotating...")
            _next_model()
            time.sleep(2)
        except Exception as e:
            logger.error(f"[LLM] Error on attempt {attempt+1}: {e}")
            time.sleep(2)

    raise RuntimeError(f"LLM failed after {retries} attempts.")


def chat_json(messages: list, system: str = None, **kwargs) -> dict:
    """
    Like chat() but parses the response as JSON.
    Strips markdown fences if the model wraps output in ```json ... ```.
    """
    raw = chat(messages, system=system, **kwargs)
    # Strip markdown fences
    clean = raw.strip()
    if clean.startswith("```"):
        clean = clean.split("\n", 1)[-1]
        if clean.endswith("```"):
            clean = clean.rsplit("```", 1)[0]
    try:
        return json.loads(clean.strip())
    except json.JSONDecodeError as e:
        logger.error(f"[LLM] JSON parse failed: {e}\nRaw:\n{raw[:500]}")
        raise
