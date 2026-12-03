"""Claude access for all agent steps.

  call_json(name, system, user, key=None, model=MODEL_MAIN) -> dict
  call_text(name, system, user, model=MODEL_CHEAP) -> str
  load_prompt(name) -> str            # reads prompts/<name>.md

Mock mode (LLM_MOCK=1, the default): returns canned output from fixtures/llm/<name>.json.
  * If that file has a top-level "_by_key" object, the payload for `key` is returned
    (falls back to "_default" if present, else raises MissingFixture).
  * Otherwise the whole file is the payload.
  Canned output is clearly NOT real Claude output; callers should record `llm_mock` in results.

Real mode (LLM_MOCK=0): calls the Anthropic API with config.MODEL_MAIN / MODEL_CHEAP only.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import config

ROOT = Path(__file__).resolve().parent
FIXTURES = ROOT / "fixtures" / "llm"
PROMPTS = ROOT / "prompts"
USAGE_LOG = ROOT / "cache" / "llm_usage.jsonl"

ALLOWED_MODELS = {config.MODEL_MAIN, config.MODEL_CHEAP}
SESSION_USAGE: list[dict] = []   # token usage of real calls made by this process


class MissingFixture(Exception):
    pass


class LLMError(Exception):
    pass


def load_prompt(name: str) -> str:
    p = PROMPTS / f"{name}.md"
    if not p.exists():
        raise FileNotFoundError(f"prompt file missing: {p}")
    return p.read_text()


def _fixture(name: str, key: str | None) -> Any:
    p = FIXTURES / f"{name}.json"
    if not p.exists():
        raise MissingFixture(f"no canned fixture for LLM call '{name}' at {p}")
    data = json.loads(p.read_text())
    if isinstance(data, dict) and "_by_key" in data:
        by = data["_by_key"]
        if key is not None and key in by:
            return by[key]
        if "_default" in data:
            return data["_default"]
        raise MissingFixture(f"fixture '{name}' has no entry for key '{key}'")
    return data


def _strip_json(text: str) -> Any:
    t = text.strip()
    m = re.search(r"```(?:json)?\s*(.*?)```", t, re.S)
    if m:
        t = m.group(1).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        start, end = t.find("{"), t.rfind("}")
        if start != -1 and end > start:
            return json.loads(t[start : end + 1])
        raise


def _log_usage(name: str, model: str, usage: Any) -> None:
    try:
        USAGE_LOG.parent.mkdir(exist_ok=True)
        rec = {
            "name": name,
            "model": model,
            "input_tokens": getattr(usage, "input_tokens", None),
            "output_tokens": getattr(usage, "output_tokens", None),
            "ts": datetime.now(timezone.utc).isoformat(),
        }
        SESSION_USAGE.append(rec)
        with USAGE_LOG.open("a") as f:
            f.write(json.dumps(rec) + "\n")
    except Exception:  # noqa: BLE001 - logging must never break a step
        pass


def _client():
    import anthropic

    # Verify TLS with certifi's CA bundle instead of the macOS keychain: the keychain lookup fails inside
    # sandboxed shells (OSStatus -26276) while the bundled list works everywhere.
    import certifi
    return anthropic.Anthropic(  # reads ANTHROPIC_API_KEY from env (.env loaded below)
        http_client=anthropic.DefaultHttpxClient(verify=certifi.where()), timeout=120.0)


def _ensure_env() -> None:
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")


def _real_text(name: str, system: str, user: str, model: str, max_tokens: int, **extra: Any) -> str:
    if model not in ALLOWED_MODELS:
        raise LLMError(f"model {model} not allowed; use {sorted(ALLOWED_MODELS)}")
    _ensure_env()
    resp = _client().messages.create(
        model=model,
        max_tokens=max_tokens,
        system=system,
        messages=[{"role": "user", "content": user}],
        **extra,
    )
    _log_usage(name, model, getattr(resp, "usage", None))
    return "".join(b.text for b in resp.content if getattr(b, "type", "") == "text")


def call_json(
    name: str,
    system: str,
    user: str,
    *,
    key: str | None = None,
    model: str | None = None,
    max_tokens: int = 4000,
) -> Any:
    """Return parsed JSON. `name` identifies the call (and its fixture). `key` selects a
    per-item fixture in mock mode (e.g. an item id)."""
    if config.llm_mock():
        return _fixture(name, key)
    return call_json_real(name, system, user, model=model, max_tokens=max_tokens)


def call_json_real(
    name: str,
    system: str,
    user: str,
    *,
    model: str | None = None,
    max_tokens: int = 4000,
    **extra: Any,
) -> Any:
    """call_json without the mock check (used by Live mode classification). `extra` goes to the API."""
    model = model or config.MODEL_MAIN
    sys_json = system + "\n\nRespond with a single valid JSON object only. No prose, no markdown fences."
    # Real-mode results are cached by (name, model, system, user) so a rerun after a crash reuses the
    # exact same text (and therefore the same Flashpoint cache keys) instead of paying again.
    cache_key = hashlib.sha256(json.dumps([name, model, sys_json, user]).encode()).hexdigest()[:20]
    cache_file = ROOT / "cache" / f"llm_{name}_{cache_key}.json"
    if cache_file.exists():
        return json.loads(cache_file.read_text())
    last: Exception | None = None
    for _ in range(2):
        text = _real_text(name, sys_json, user, model, max_tokens, **extra)
        try:
            parsed = _strip_json(text)
            cache_file.parent.mkdir(exist_ok=True)
            cache_file.write_text(json.dumps(parsed))
            return parsed
        except json.JSONDecodeError as e:
            last = e
            user = user + "\n\n(Your previous reply was not valid JSON. Reply with valid JSON only.)"
    raise LLMError(f"could not parse JSON from '{name}': {last}")


def call_text(
    name: str,
    system: str,
    user: str,
    *,
    key: str | None = None,
    model: str | None = None,
    max_tokens: int = 1500,
) -> str:
    if config.llm_mock():
        data = _fixture(name, key)
        return data if isinstance(data, str) else json.dumps(data)
    return _real_text(name, system, user, model or config.MODEL_CHEAP, max_tokens)
