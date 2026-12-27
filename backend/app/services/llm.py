"""LLM access: Claude (default) or OpenAI, with retries, provider fallback and a dry-run mock.

Every call returns parsed JSON. Callers pass a `mock` function used in dry-run mode
(or when no key is configured) so the whole pipeline is testable offline.
"""
import json
import logging
import re
import time
from typing import Callable

from ..config import get_settings
from ..models import Workspace
from .secrets import get_secret, is_dry_run

log = logging.getLogger(__name__)
settings = get_settings()


class LLMError(RuntimeError):
    pass


def extract_json(text: str) -> dict:
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise LLMError(f"No JSON object in model output: {text[:200]}")
    return json.loads(text[start : end + 1])


def _call_anthropic(api_key: str, system: str, user: str, fast: bool, max_tokens: int) -> str:
    import anthropic

    client = anthropic.Anthropic(api_key=api_key, timeout=60.0, max_retries=2)
    model = settings.anthropic_fast_model if fast else settings.anthropic_model
    kwargs = dict(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
        # Short, structured outputs: low effort keeps cost and latency down.
        output_config={"effort": "low"},
    )
    if model.startswith(("claude-opus-5", "claude-sonnet-5-5", "claude-fable")):
        # Server-side fallback: if the model declines, the API reruns on a fallback model.
        response = client.beta.messages.create(
            betas=["server-side-fallback-2026-07-01"], fallbacks="default", **kwargs
        )
    else:
        response = client.messages.create(**kwargs)
    if response.stop_reason == "refusal":
        raise LLMError("Model declined the request")
    return "".join(b.text for b in response.content if b.type == "text")


def _call_openai(api_key: str, system: str, user: str, max_tokens: int) -> str:
    from openai import OpenAI

    client = OpenAI(api_key=api_key, timeout=60.0, max_retries=2)
    response = client.chat.completions.create(
        model=settings.openai_model,
        max_tokens=max_tokens,
        response_format={"type": "json_object"},
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
    )
    return response.choices[0].message.content or ""


def complete_json(
    system: str,
    user: str,
    mock: Callable[[], dict],
    ws: Workspace | None = None,
    fast: bool = False,
    max_tokens: int = 2000,
) -> dict:
    anthropic_key = get_secret(ws, "anthropic_api_key")
    openai_key = get_secret(ws, "openai_api_key")
    if is_dry_run() or not (anthropic_key or openai_key):
        return mock()

    system = system + "\n\nRespond with a single JSON object only. No prose, no markdown fences."
    providers: list[tuple[str, Callable[[], str]]] = []
    primary = settings.llm_provider
    if anthropic_key:
        providers.append(("anthropic", lambda: _call_anthropic(anthropic_key, system, user, fast, max_tokens)))
    if openai_key:
        providers.append(("openai", lambda: _call_openai(openai_key, system, user, max_tokens)))
    providers.sort(key=lambda p: p[0] != primary)

    last_error: Exception | None = None
    for name, call in providers:
        for attempt in range(2):  # one retry for malformed JSON; the SDKs already retry 429/5xx
            try:
                return extract_json(call())
            except (json.JSONDecodeError, LLMError) as e:
                last_error = e
                log.warning("LLM %s bad output (attempt %s): %s", name, attempt + 1, e)
            except Exception as e:  # network / auth / rate limit after SDK retries -> next provider
                last_error = e
                log.warning("LLM %s failed: %s", name, e)
                time.sleep(1)
                break
    raise LLMError(f"All LLM providers failed: {last_error}")
