"""Research step 2: generate candidate messages across a dimension grid, plus anchors."""
from __future__ import annotations

import json
import random
from pathlib import Path

import config
import llm
from contracts import Candidate, Emit, make_event

ROOT = Path(__file__).resolve().parent.parent
FRAMES = ["economic", "housing", "local_control", "neighborhood", "fairness"]
MESSENGERS = ["local_host", "longtime_resident", "city_economist", "company"]
EVIDENCE = ["number", "story", "comparison", "none"]
ASKS = ["reject", "amend", "study"]
GRID = {"frame": FRAMES, "messenger": MESSENGERS, "evidence": EVIDENCE, "ask": ASKS}
PARAPHRASE_PARENT_INDEX = 2   # the 3rd generated message is paraphrased for the noise floor


def sample_cells(n: int, seed: int = 11) -> list[dict]:
    """Greedy diverse sample of n grid cells: prefer values not yet used."""
    rng = random.Random(seed)
    counts = {dim: {v: 0 for v in vals} for dim, vals in GRID.items()}
    chosen: list[dict] = []
    seen: set[tuple] = set()
    for _ in range(n):
        best, best_score = None, -1.0
        for _try in range(60):
            cell = {dim: rng.choice(vals) for dim, vals in GRID.items()}
            key = tuple(cell.values())
            if key in seen:
                continue
            score = sum(1.0 / (1 + counts[d][v]) for d, v in cell.items())
            if score > best_score:
                best, best_score = cell, score
        if best is None:
            break
        seen.add(tuple(best.values()))
        for d, v in best.items():
            counts[d][v] += 1
        chosen.append(best)
    return chosen


def _company_facts(city: str) -> dict:
    try:
        prof = json.loads((ROOT / "company_profile.json").read_text())
    except Exception:  # noqa: BLE001
        return {}
    return {"company": prof.get("company"), "city_facts": prof.get("cities", {}).get(city, {})}


def control_text(item: dict) -> str:
    p = item["proposal"]
    return f"{item['city']} is considering a proposal: {p['title']}. {p['summary']}"


def negative_text(item: dict) -> str:
    return "Hosthaven would like you to oppose this proposal. We think it is a bad idea and hope you will agree with us."


def _anchors(item: dict, messages: list[Candidate], para_text: str | None) -> list[Candidate]:
    anchors: list[Candidate] = [
        {"id": "c00", "kind": "message", "text": control_text(item), "dims": {}, "parent_id": None, "anchor": "control"},
        {"id": "n00", "kind": "message", "text": negative_text(item), "dims": {"frame": "none", "messenger": "company", "evidence": "none", "ask": "reject"},
         "parent_id": None, "anchor": "negative_control"},
    ]
    if len(messages) > PARAPHRASE_PARENT_INDEX and para_text:
        parent = messages[PARAPHRASE_PARENT_INDEX]
        anchors.append({"id": "p01", "kind": "message", "text": para_text, "dims": dict(parent["dims"]),
                        "parent_id": None, "anchor": f"paraphrase_of:{parent['id']}"})
    return anchors


def generate_candidates(item: dict, segments: list[dict], objections: list[dict] | None = None,
                        n: int = config.N_CANDIDATES, emit: Emit = lambda e: None) -> list[Candidate]:
    """Return anchors (c00, n00, p01) followed by n generated messages m01..."""
    cells = sample_cells(n)
    user = json.dumps({
        "proposal": item["proposal"], "city": item["city"], "company": _company_facts(item["city"]),
        "segments": [{"key": s["key"], "share": s["share"]} for s in segments],
        "known_objections": objections or [],
        "cells": [{"index": i, **c} for i, c in enumerate(cells)],
        "paraphrase_message_index": PARAPHRASE_PARENT_INDEX,
    }, indent=1)
    out = llm.call_json("generate", llm.load_prompt("generate"), user, key=item["id"], model=config.MODEL_MAIN, max_tokens=6000)
    raw = out.get("messages", [])[:n]
    messages: list[Candidate] = []
    for i, m in enumerate(raw):
        text = (m.get("text") or "").strip()
        if not text:
            continue
        dims = m.get("dims") or (cells[i] if i < len(cells) else {})
        messages.append({"id": f"m{len(messages)+1:02d}", "kind": "message", "text": text,
                         "dims": {k: dims.get(k) for k in GRID}, "parent_id": None, "anchor": None})
    para = (out.get("paraphrase") or {}).get("text")
    result = _anchors(item, messages, para) + messages
    used = {k: sorted({m["dims"][k] for m in messages}) for k in GRID}
    emit(make_event("research", "progress", f"Generated {len(messages)} candidate messages across the grid + 3 anchors (control, negative control, paraphrase)",
                    {"dims_used": used}))
    emit(make_event("research", "decision",
                    f"Claude decided to test frames {', '.join(used['frame'])} and messengers {', '.join(used['messenger'])} "
                    f"because a sampled grid lets us attribute lift to ingredients, not just whole messages",
                    {"dims_used": used}))
    return result
