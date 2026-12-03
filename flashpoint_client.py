"""Flashpoint client: wallet auth + x402 payment + tool calls + caching.

Safety defaults:
  * MOCK_MODE is ON unless env MOCK_MODE=0. Mock mode never touches the network or pays.
  * Cached responses are always reused (unless refresh=True). Cache hits are free.
  * A real paid call needs allow_paid=True AND MOCK_MODE off. Otherwise it raises.
  * We refuse to sign a payment larger than the expected price for that tool call.
  * A hard total-spend ceiling (config.TOTAL_SPEND_CEILING) is checked before every paid call.
  * Secrets are read from .env and never printed or logged.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import httpx
from dotenv import load_dotenv

import config

ROOT = Path(__file__).resolve().parent
CACHE_DIR = ROOT / "cache"
SPEND_LOG = CACHE_DIR / "spend_log.jsonl"
FIXTURE_DIR = ROOT / "fixtures" / "flashpoint"

load_dotenv(ROOT / ".env")

BASE_URL = "https://api.flashpoint.ai"
MCP_URL = f"{BASE_URL}/mcp"

# USDC prices from CLAUDE.md. `panel` depends on the action.
PRICES: dict[str, float] = {
    "demographics": 0.05,
    "tool_survey": 0.50,
    "presentation": 0.25,
    "chat": 0.01,
}
# `run` is deliberately absent: docs say a direct panel `run` is unsupported (only via `chat`).
PANEL_PRICES: dict[str, float] = {
    "create": 0.50,
    "create_and_run": 0.60,
    "recruit": 0.50,
}
UNSUPPORTED_PANEL_ACTIONS = {"run"}

# Per-tool HTTP timeouts in seconds (tool_survey takes 60-600 s; panel runs can be long).
DEFAULT_TIMEOUT = 120.0
TOOL_TIMEOUTS: dict[str, float] = {
    "tool_survey": 660.0,
    "panel": 3000.0,         # create_and_run
    "presentation": 300.0,
}


def timeout_for(tool: str, args: dict[str, Any] | None = None) -> float:
    return TOOL_TIMEOUTS.get(tool, DEFAULT_TIMEOUT)


def is_mock_mode() -> bool:
    return os.getenv("MOCK_MODE", "1") != "0"


class FlashpointError(Exception):
    pass


class PaidCallNotAllowed(FlashpointError):
    pass


class SpendCeilingExceeded(FlashpointError):
    """total_spend() + expected cost would exceed config.TOTAL_SPEND_CEILING. Nothing is paid."""


# --------------------------------------------------------------------------- #
# Cost, cache, spend log
# --------------------------------------------------------------------------- #
def expected_cost(tool: str, args: dict[str, Any]) -> float:
    if tool == "panel":
        action = args.get("action", "")
        if action in UNSUPPORTED_PANEL_ACTIONS:
            raise FlashpointError(f"panel action '{action}' is not supported on the direct path")
        return PANEL_PRICES.get(action, 0.60)
    if tool == "payment_confirmation":
        return 10.0  # dynamic; never auto-pay without a higher explicit cap
    return PRICES.get(tool, 0.50)


def _cache_path(tool: str, args: dict[str, Any]) -> Path:
    key = json.dumps({"tool": tool, "args": args}, sort_keys=True)
    digest = hashlib.sha256(key.encode()).hexdigest()[:16]
    return CACHE_DIR / f"{tool}_{digest}.json"


def _read_cache(tool: str, args: dict[str, Any]) -> dict | None:
    p = _cache_path(tool, args)
    if p.exists():
        return json.loads(p.read_text())
    return None


def _write_cache(tool: str, args: dict[str, Any], result: Any) -> None:
    CACHE_DIR.mkdir(exist_ok=True)
    _cache_path(tool, args).write_text(
        json.dumps({"tool": tool, "args": args, "result": result}, indent=2)
    )


def _append_log(entry: dict[str, Any]) -> None:
    CACHE_DIR.mkdir(exist_ok=True)
    with SPEND_LOG.open("a") as f:
        f.write(json.dumps(entry) + "\n")


def log_spend(tool: str, args: dict[str, Any], cost: float, *, status: str = "confirmed",
              pay_to: str | None = None) -> str:
    """Append a spend entry and return its id. status: pending | confirmed | failed.

    pending = payment header sent, outcome unknown (counted as spent, conservatively).
    """
    entry_id = uuid.uuid4().hex[:12]
    entry = {"id": entry_id, "tool": tool, "args": args, "cost_usdc": cost, "status": status,
             "timestamp": datetime.now(timezone.utc).isoformat()}
    if pay_to:
        entry["pay_to"] = pay_to
    _append_log(entry)
    return entry_id


def mark_spend(entry_id: str, status: str) -> None:
    """Record a status change (confirmed | failed) for an earlier entry (append-only log)."""
    _append_log({"id": entry_id, "update": True, "status": status,
                 "timestamp": datetime.now(timezone.utc).isoformat()})


def spend_entries() -> list[dict]:
    """Spend entries with the latest status applied. Legacy lines (no id/status) are confirmed."""
    if not SPEND_LOG.exists():
        return []
    entries: dict[str, dict] = {}
    order: list[dict] = []
    for line in SPEND_LOG.read_text().splitlines():
        if not line.strip():
            continue
        d = json.loads(line)
        if d.get("update"):
            if d.get("id") in entries:
                entries[d["id"]]["status"] = d["status"]
            continue
        d.setdefault("status", "confirmed")
        order.append(d)
        if d.get("id"):
            entries[d["id"]] = d
    return order


def total_spend() -> float:
    """Pending + confirmed spend (failed entries excluded)."""
    return round(sum(e.get("cost_usdc", 0.0) for e in spend_entries() if e["status"] != "failed"), 4)


# --------------------------------------------------------------------------- #
# Wallet auth (EIP-191) -> JWT
# --------------------------------------------------------------------------- #
class _Auth:
    token: str | None = None
    expires_at: float = 0.0


def _account():
    from eth_account import Account

    key = os.getenv("WALLET_PRIVATE_KEY")
    if not key:
        raise FlashpointError("WALLET_PRIVATE_KEY is missing from .env")
    return Account.from_key(key)


def get_jwt(force: bool = False) -> str:
    """Return a valid JWT, re-authenticating if missing or within 5 min of expiry."""
    if not force and _Auth.token and time.time() < _Auth.expires_at - 300:
        return _Auth.token

    from eth_account.messages import encode_defunct

    address = os.getenv("WALLET_ADDRESS")
    if not address:
        raise FlashpointError("WALLET_ADDRESS is missing from .env")
    acct = _account()
    if acct.address.lower() != address.lower():
        raise FlashpointError("WALLET_ADDRESS does not match WALLET_PRIVATE_KEY")

    with httpx.Client(timeout=30) as http:
        r = http.post(f"{BASE_URL}/auth/wallet/challenge", json={"address": address})
        if r.status_code >= 400:
            raise FlashpointError(f"challenge failed: HTTP {r.status_code} {r.text[:300]}")
        ch = r.json()
        signed = acct.sign_message(encode_defunct(text=ch["message_to_sign"]))
        sig = signed.signature.hex()
        if not sig.startswith("0x"):
            sig = "0x" + sig
        r = http.post(
            f"{BASE_URL}/auth/wallet/token",
            json={"address": address, "nonce": ch["nonce"], "signature": sig},
        )
        if r.status_code >= 400:
            raise FlashpointError(f"token failed: HTTP {r.status_code} {r.text[:300]}")
        data = r.json()

    token = data.get("token") or data.get("access_token") or data.get("jwt")
    if not token:
        raise FlashpointError(f"no token in auth response (keys: {list(data)})")
    _Auth.token = token
    _Auth.expires_at = time.time() + 3600
    return token


# --------------------------------------------------------------------------- #
# x402 payment
# --------------------------------------------------------------------------- #
def _x402_http_client():
    from x402 import x402ClientSync
    from x402.http.x402_http_client import x402HTTPClientSync
    from x402.mechanisms.evm.exact import register_exact_evm_client
    from x402.mechanisms.evm.signers import EthAccountSigner

    client = x402ClientSync()
    register_exact_evm_client(client, EthAccountSigner(_account()))
    return x402HTTPClientSync(client)


def _normalize_402_body(body: bytes) -> bytes:
    """Flashpoint's 402 body is documented without x402Version; the library needs it."""
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        return body
    if isinstance(data, dict) and "x402Version" not in data:
        data["x402Version"] = 1
        return json.dumps(data).encode()
    return body


def _amount_usdc(body: bytes) -> float | None:
    try:
        acc = json.loads(body)["accepts"][0]
        raw = acc.get("maxAmountRequired") or acc.get("amount")
        return int(raw) / 1_000_000
    except Exception:
        return None


USDC_DECIMALS = 1_000_000
BASE_NETWORKS = {"base", "eip155:8453"}   # Base mainnet (v1 name, v2 CAIP-2 id)


def _g(obj: Any, *names: str) -> Any:
    """Read the first present attribute/key from a pydantic model or dict."""
    for n in names:
        if isinstance(obj, dict) and n in obj:
            return obj[n]
        if hasattr(obj, n):
            return getattr(obj, n)
    return None


def verify_signed_payload(payload: Any, max_cost: float) -> dict[str, Any]:
    """Assert the SIGNED x402 payload pays <= max_cost on Base. Returns what it saw (incl. payTo).

    Handles x402 v1 (payload.network, payload.payload.authorization) and v2 (payload.accepted.*).
    The amount is read from the signed EIP-3009 authorization `value`, the network from the payload
    itself, so this checks what we actually signed, not what the 402 body claimed.
    """
    if payload is None:
        raise FlashpointError("no signed payment payload to verify; refusing to send payment")
    accepted = _g(payload, "accepted")
    network = _g(accepted, "network") if accepted is not None else _g(payload, "network")
    inner = _g(payload, "payload") or {}
    auth = _g(inner, "authorization") or {}
    value = _g(auth, "value")
    pay_to = _g(auth, "to") or (_g(accepted, "pay_to", "payTo") if accepted is not None else None)
    asset = _g(accepted, "asset") if accepted is not None else None
    if value is None:
        raise FlashpointError("signed payload has no authorization value; refusing to send payment")
    amount = int(value) / USDC_DECIMALS
    if amount > max_cost + 1e-9:
        raise FlashpointError(f"signed payment is ${amount:.4f}, above the ${max_cost:.4f} cap; refusing")
    if str(network).lower() not in BASE_NETWORKS:
        raise FlashpointError(f"signed payment network is {network!r}, not Base; refusing")
    return {"amount_usdc": amount, "network": str(network), "pay_to": pay_to, "asset": asset}


def build_payment_headers(resp: httpx.Response, max_cost: float) -> tuple[dict[str, str], dict[str, Any]]:
    """Sign a payment for a 402 response. Returns (headers, verified_info).

    Two checks: the 402 body amount (before signing), then the decoded SIGNED payload (amount <=
    max_cost, network is Base). payTo is logged from what we saw, never hardcoded.
    """
    amount = _amount_usdc(resp.content)
    if amount is None:
        raise FlashpointError("could not read the amount from the 402 response")
    if amount > max_cost + 1e-9:
        raise FlashpointError(
            f"402 asks for ${amount:.4f} but expected at most ${max_cost:.4f}; refusing to pay"
        )
    http_client = _x402_http_client()
    headers, payload = http_client.handle_402_response(
        dict(resp.headers), _normalize_402_body(resp.content), MCP_URL
    )
    info = verify_signed_payload(payload, max_cost)
    # Flashpoint documents X-PAYMENT; x402 v2 uses PAYMENT-SIGNATURE. Same value, send both.
    if "PAYMENT-SIGNATURE" in headers:
        headers = {**headers, "X-PAYMENT": headers["PAYMENT-SIGNATURE"]}
    return headers, info


# --------------------------------------------------------------------------- #
# MCP tool calls
# --------------------------------------------------------------------------- #
def _rpc_body(tool: str, args: dict[str, Any]) -> dict:
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool, "arguments": args},
    }


def _parse_rpc_response(resp: httpx.Response) -> Any:
    text = resp.text
    if "text/event-stream" in resp.headers.get("content-type", ""):
        datas = [ln[5:].strip() for ln in text.splitlines() if ln.startswith("data:")]
        text = datas[-1] if datas else "{}"
    msg = json.loads(text)
    if "error" in msg:
        raise FlashpointError(f"tool error: {msg['error']}")
    return msg.get("result", msg)


class _Session:
    id: str | None = None
    jwt: str | None = None


def _base_headers() -> dict[str, str]:
    return {
        "Authorization": f"Bearer {get_jwt()}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }


def _ensure_session(http: httpx.Client) -> str:
    """MCP handshake: initialize -> read Mcp-Session-Id -> notifications/initialized."""
    jwt = get_jwt()
    if _Session.id and _Session.jwt == jwt:
        return _Session.id
    init = {
        "jsonrpc": "2.0",
        "id": 0,
        "method": "initialize",
        "params": {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "policy-pulse", "version": "0.1"},
        },
    }
    r = http.post(MCP_URL, json=init, headers=_base_headers())
    if r.status_code >= 400:
        raise FlashpointError(f"initialize failed: HTTP {r.status_code} {r.text[:300]}")
    sid = r.headers.get("mcp-session-id")
    if not sid:
        raise FlashpointError("initialize returned no Mcp-Session-Id header")
    http.post(
        MCP_URL,
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers={**_base_headers(), "Mcp-Session-Id": sid},
    )
    _Session.id, _Session.jwt = sid, jwt
    return sid


def _post_mcp(http: httpx.Client, tool: str, args: dict, extra: dict | None = None) -> httpx.Response:
    headers = {
        **_base_headers(),
        "Mcp-Session-Id": _ensure_session(http),
        **(extra or {}),
    }
    return http.post(MCP_URL, json=_rpc_body(tool, args), headers=headers)


def probe_402(tool: str, args: dict[str, Any]) -> dict:
    """FREE diagnostic: send the call with no payment, inspect the 402, and test that we
    can build (but NOT send) a payment header. Nothing is charged or logged."""
    with httpx.Client(timeout=60) as http:
        r = _post_mcp(http, tool, args)
    info: dict[str, Any] = {"status": r.status_code}
    if r.status_code == 402:
        info["amount_usdc"] = _amount_usdc(r.content)
        try:
            hdrs, _info = build_payment_headers(r, expected_cost(tool, args))
            info["payment_header_built"] = sorted(hdrs)  # header NAMES only
        except Exception as e:  # noqa: BLE001
            info["payment_header_error"] = f"{type(e).__name__}: {e}"
        info["body_keys"] = list(json.loads(r.content)) if r.content else []
    else:
        info["body_preview"] = r.text[:200]
    return info


def unwrap(result: Any) -> Any:
    """Return the inner `result` of an MCP tool response.

    Real shape: {"content": [{"type": "text", "text": "<json: task_id/status/result>"}], ...}.
    Falls back to structuredContent, then to the input itself if it is not MCP-shaped.
    """
    if not isinstance(result, dict):
        return result
    content = result.get("content")
    if isinstance(content, list) and content and isinstance(content[0], dict):
        text = content[0].get("text")
        if isinstance(text, str):
            try:
                parsed = json.loads(text)
            except json.JSONDecodeError:
                return text
            if isinstance(parsed, dict) and "result" in parsed:
                return parsed["result"]
            return parsed
    sc = result.get("structuredContent")
    if isinstance(sc, dict):
        return sc.get("result", sc)
    return result


def _wrap_mcp(inner: Any, tool: str) -> dict:
    """Wrap an inner result in the real MCP response shape (so unwrap() works the same)."""
    body = {"task_id": f"mock-{tool}", "task_name": tool, "status": "completed", "result": inner}
    return {"content": [{"type": "text", "text": json.dumps(body)}], "isError": False, "mock": True}


def _load_fixture(name: str) -> dict:
    p = FIXTURE_DIR / f"{name}.json"
    if not p.exists():
        return {}
    return json.loads(p.read_text())


def _mock_response(tool: str, args: dict[str, Any]) -> dict:
    """Realistic fake response from fixtures/flashpoint/<tool>.json, in MCP shape. Never pays."""
    seed = hashlib.sha256(json.dumps(args, sort_keys=True, default=str).encode()).hexdigest()[:8]
    if tool == "demographics":
        inner = _load_fixture("demographics")
        loc = str(args.get("location", "00000"))
        try:
            inner["demographics"]["location"]["query"] = f"zip code tabulation area:{loc}"
            inner["metadata"]["location"] = loc
        except (KeyError, TypeError):
            pass
    elif tool == "tool_survey":
        inner = {**_load_fixture("tool_survey"), "survey_id": f"mock-survey-{seed}"}
    elif tool == "panel" and args.get("action") == "recruit":
        inner = _mock_recruit(args, seed)
    elif tool == "payment_confirmation":
        inner = {"status": "paid", "intent_id": args.get("intent_id"),
                 "note": "MOCK: no payment was made and no one was recruited"}
    elif tool == "panel":
        action = args.get("action", "create_and_run")
        inner = {**_load_fixture("panel_create_and_run"), "action": action,
                 "panel_id": f"mock-panel-{seed}", "survey_id": args.get("survey_id")}
    elif tool == "presentation":
        inner = {**_load_fixture("presentation"), "title": args.get("title", "")}
    else:
        inner = {"note": "synthetic placeholder, no payment made"}
    inner["_mock"] = True
    resp = _wrap_mcp(inner, tool)
    resp["tool"], resp["args"] = tool, args
    return resp


def _mock_recruit(args: dict[str, Any], seed: str) -> dict:
    """Mock `panel recruit`: a quote (scaled to the requested sample size), or, for a confirmation in the
    same conversation, an x402 payment intent. Never pays."""
    import re
    request = str(args.get("request", ""))
    if args.get("conversation_id") and re.search(r"\bconfirm", request, re.I):
        m = re.search(r"\$(\d+(?:\.\d+)?)", request)
        return {"status": "x402_payment_required", "intent_id": f"mock-intent-{seed}",
                "amount_usdc": float(m.group(1)) if m else None,
                "note": "MOCK payment intent: nothing will be charged"}
    q = _load_fixture("panel_recruit_quote")
    m = re.search(r"sample_size\D{0,3}(\d+)", request)
    n = int(m.group(1)) if m else int(q.get("estimated_completes", 40))
    per = float(q.get("cost_per_complete", 1.85))
    return {**q, "estimated_completes": n, "total_cost": f"{per * n:.2f}",
            "conversation_id": f"mock-conv-{seed}", "survey_id": args.get("survey_id")}


FAILED_STATUSES = {"failed", "error", "errored", "cancelled", "canceled"}


def tool_error(result: Any) -> str | None:
    """Return a short reason if an MCP result is a tool-level failure (isError / failed status)."""
    if not isinstance(result, dict):
        return None
    if result.get("isError"):
        return f"isError: {str(unwrap(result))[:200]}"
    inner = None
    try:
        content = result.get("content")
        if isinstance(content, list) and content and isinstance(content[0], dict):
            inner = json.loads(content[0].get("text", ""))
    except (json.JSONDecodeError, TypeError):
        inner = None
    if isinstance(inner, dict) and str(inner.get("status", "")).lower() in FAILED_STATUSES:
        return f"status={inner.get('status')}: {str(inner.get('error') or inner.get('result'))[:200]}"
    return None


def call_tool(
    tool: str,
    args: dict[str, Any],
    *,
    refresh: bool = False,
    allow_paid: bool = False,
    on_event: Callable[[str], None] | None = None,
    max_cost: float | None = None,
) -> dict:
    """Call a Flashpoint tool. Cache first; mock mode never pays; real calls need allow_paid.

    max_cost: for dynamic-price calls (payment_confirmation), the most we will sign for: the amount a
    person approved. It replaces the fixed price for the ceiling check and the payment cap, and the
    spend log records the amount actually signed.
    """
    emit = on_event or (lambda s: None)

    if not refresh:
        cached = _read_cache(tool, args)
        if cached is not None:
            emit(f"{tool}: using cached result (free)")
            return cached["result"]

    if is_mock_mode():
        emit(f"{tool}: MOCK_MODE on, returning fake result (free)")
        return _mock_response(tool, args)

    if not allow_paid:
        raise PaidCallNotAllowed(
            f"{tool} would cost ~${expected_cost(tool, args):.2f}; pass allow_paid=True to confirm"
        )

    cost = float(max_cost) if max_cost is not None else expected_cost(tool, args)
    spent = total_spend()
    if spent + cost > config.TOTAL_SPEND_CEILING + 1e-9:
        raise SpendCeilingExceeded(
            f"{tool} (~${cost:.2f}) would take total spend from ${spent:.2f} past the "
            f"${config.TOTAL_SPEND_CEILING:.2f} ceiling; not paying"
        )
    emit(f"{tool}: paid call (~${cost:.2f})")
    entry_id: str | None = None
    with httpx.Client(timeout=timeout_for(tool, args)) as http:
        r = _post_mcp(http, tool, args)
        if r.status_code == 401:
            get_jwt(force=True)
            r = _post_mcp(http, tool, args)
        if r.status_code == 402:
            pay_headers, info = build_payment_headers(r, cost)
            # Count the payment as spent BEFORE the retry: if the call dies mid-way the money may
            # still have settled, so the pending entry stays counted until proven otherwise.
            if max_cost is not None:
                cost = round(float(info["amount_usdc"]), 6)   # dynamic price: log what was signed
            entry_id = log_spend(tool, args, cost, status="pending", pay_to=info.get("pay_to"))
            emit(f"{tool}: signed ${info['amount_usdc']:.2f} on {info['network']} to {info['pay_to']} (pending)")
            r = _post_mcp(http, tool, args, extra=pay_headers)
        if r.status_code >= 400:
            # HTTP failure after paying: settlement unknown, so the entry stays pending (counted).
            raise FlashpointError(f"{tool} failed: HTTP {r.status_code} {r.text[:300]}")
        result = _parse_rpc_response(r)

    err = tool_error(result)
    if err:
        if entry_id:
            mark_spend(entry_id, "failed")  # docs: a call whose worker errors is not settled
        raise FlashpointError(f"{tool} returned an error and was not cached: {err}")
    _write_cache(tool, args, result)
    if entry_id:
        mark_spend(entry_id, "confirmed")
        emit(f"{tool}: paid ${cost:.2f}; total spend ${total_spend():.2f}")
    return result
