"""CLASSIFY: label swept documents. Claude Haiku in batches (prompts/classify.md), with a code keyword
fallback when the LLM is off, fails or skips a document. Every label records its method."""
from __future__ import annotations

import json
import re
from typing import Callable

import config
import llm
from steps import sources, store
from steps.sources.live_common import mentions
from steps.sources.news_rss import is_local

BATCH = 20
MAX_TOKENS = 4000
MAX_FAILURES = 2          # consecutive failed batches before the rest of the sweep uses keywords
TYPES = ("ban", "cap", "moratorium", "licensing", "study", "tax", "enforcement", "other", "none")
STAGES = ("floated", "drafted", "hearing_scheduled", "on_agenda", "passed", "failed", "none")
STANCES = ("restrictive", "permissive", "neutral")
RESTRICTIVE = ("ban", "cap", "moratorium", "enforcement")
PATTERNS = (("ban", r"\b(ban|bans|banned|banning|prohibit\w*)\b"),
            ("cap", r"\b(cap|caps|capped|capping)\b|\blimit\w*\b.*\bnights\b|\b90[- ]night"),
            ("moratorium", r"\bmoratori\w+"),
            ("licensing", r"\b(licen[cs]\w*|permit\w*|registration)\b"),
            ("study", r"\b(study|task force|report)\b"),
            ("tax", r"\b(tax|taxes|occupancy tax)\b|(?-i:\bHOT\b)"))


def _short(text: str, words: int = 25) -> str:
    w = (text or "").split()
    return " ".join(w[:words]) + ("..." if len(w) > words else "")


def keyword_classify(doc: dict, cfg: dict, keywords: list[str]) -> dict:
    blob = f"{doc.get('title', '')} {doc.get('text', '')}"
    here = doc.get("source") == "legistar" or mentions(blob, cfg.get("news_terms", [])) or is_local(doc, cfg)
    relevant = bool(here and mentions(blob, keywords))
    ptype = next((t for t, rx in PATTERNS if re.search(rx, blob, re.I)), "other") if relevant else "none"
    meta = doc.get("meta") or {}
    stage = (meta.get("stage_hint") or ("floated" if doc.get("kind") == "news" else "drafted")) if relevant else "none"
    return {"relevant": relevant, "market_match": bool(here), "policy_type": ptype, "stage": stage,
            "vote_date": meta.get("vote_date_hint"),
            "stance": "restrictive" if ptype in RESTRICTIVE else "neutral",
            "summary": _short(doc.get("title", "")), "confidence": 0.4, "method": "keyword"}


def normalize(raw: dict, doc: dict) -> dict | None:
    """Validate one LLM result; None if unusable."""
    if not isinstance(raw, dict) or not isinstance(raw.get("relevant"), bool):
        return None
    match = raw.get("market_match") is not False
    relevant = raw["relevant"] and match

    def pick(key, allowed, default):
        return raw.get(key) if raw.get(key) in allowed else default
    vote = raw.get("vote_date")
    try:
        conf = min(1.0, max(0.0, float(raw.get("confidence", 0.5))))
    except (TypeError, ValueError):
        conf = 0.5
    return {"relevant": relevant, "market_match": match,
            "policy_type": pick("policy_type", TYPES, "other") if relevant else "none",
            "stage": pick("stage", STAGES, "floated") if relevant else "none",
            "vote_date": vote if isinstance(vote, str) and re.fullmatch(r"\d{4}-\d{2}-\d{2}", vote) else None,
            "stance": pick("stance", STANCES, "neutral"),
            "summary": _short(str(raw.get("summary") or doc.get("title", ""))),
            "confidence": conf, "method": "llm"}


def payload(docs: list[dict], markets: dict) -> str:
    rows = []
    for i, d in enumerate(docs):
        meta = d.get("meta") or {}
        row = {"i": i, "market_city": markets.get(d["market"], {}).get("city", d["market"]), "kind": d["kind"],
               "publisher": d.get("publisher"), "published": d.get("published"), "title": d.get("title")}
        if (d.get("text") or "") != (d.get("title") or ""):
            row["text"] = (d.get("text") or "")[:600]
        hints = {k: meta[k] for k in ("matter_status", "matter_type", "body", "agenda_date", "event_date",
                                      "stage_hint") if meta.get(k)}
        if hints:
            row["meta_hints"] = hints
        rows.append(row)
    return json.dumps({"documents": rows}, ensure_ascii=False)


def _llm_batch(docs: list[dict], markets: dict) -> dict[int, dict]:
    res = llm.call_json_real("classify", llm.load_prompt("classify"), payload(docs, markets),
                             model=config.MODEL_CHEAP, max_tokens=MAX_TOKENS,
                             thinking={"type": "disabled"})   # plain labelling: no thinking tokens
    out = {}
    for r in res["results"]:
        i = r.get("i") if isinstance(r, dict) else None
        if isinstance(i, int) and 0 <= i < len(docs):
            cls = normalize(r, docs[i])
            if cls:
                out[i] = cls
    return out


def _cost(usage: list[dict]) -> float:
    return round(sum((u.get("input_tokens") or 0) * config.HAIKU_USD_PER_MTOK_IN
                     + (u.get("output_tokens") or 0) * config.HAIKU_USD_PER_MTOK_OUT for u in usage) / 1e6, 6)


def preview(conn) -> dict:
    """What an LLM sweep would send now, without calling anything (token counts are rough)."""
    docs = store.unclassified(conn, limit=5000, include_keyword=True)
    markets = sources.live_registry()["markets"]
    batches = [docs[i:i + BATCH] for i in range(0, len(docs), BATCH)]
    system = llm.load_prompt("classify")
    tokens_in = sum(len(system) + len(payload(b, markets)) for b in batches) // 4
    tokens_out = 100 * len(docs)
    return {"docs": len(docs), "batches": len(batches), "tokens_in": tokens_in, "tokens_out": tokens_out,
            "cost_usd": _cost([{"input_tokens": tokens_in, "output_tokens": tokens_out}])}


def classify_pending(conn, use_llm: bool, emit: Callable = print) -> dict:
    """Label every pending document. Returns {"llm": n, "keyword": m, "cost_usd": x}."""
    live = sources.live_registry()
    markets, keywords = live["markets"], live["keywords"]
    docs = store.unclassified(conn, limit=5000, include_keyword=use_llm)
    counts = {"llm": 0, "keyword": 0}
    start, failures = len(llm.SESSION_USAGE), 0
    for at in range(0, len(docs), BATCH):
        batch = docs[at:at + BATCH]
        labels: dict[int, dict] = {}
        if use_llm and failures < MAX_FAILURES:
            try:
                labels = _llm_batch(batch, markets)
                failures = 0
            except Exception as e:  # noqa: BLE001 - fall back to keywords and keep going
                failures += 1
                store.log_error("all", "classify", f"{type(e).__name__}: {e}")
                emit(f"Haiku batch failed ({type(e).__name__}); using keyword labels for it")
        for i, d in enumerate(batch):
            cls = labels.get(i) or keyword_classify(d, markets.get(d["market"], {}), keywords)
            counts[cls["method"]] += 1
            store.set_classification(conn, d["doc_id"], cls)
    cost = _cost(llm.SESSION_USAGE[start:])
    if docs:
        emit(f"Classified {len(docs)} documents: {counts['llm']} by Haiku, {counts['keyword']} by keywords")
    return {**counts, "cost_usd": cost}
