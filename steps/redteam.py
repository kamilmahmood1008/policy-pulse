"""Research step 3: red-team candidates (free, Claude only) and enforce the truthfulness gate."""
from __future__ import annotations

import json
import re
from pathlib import Path

import config
import llm
from contracts import Candidate, Emit, RedTeamVerdict, make_event

ROOT = Path(__file__).resolve().parent.parent
PERSONAS = ["skeptical_renter", "annoyed_neighbor", "council_staffer", "reporter"]

# Cheap code-level backstop for the most common overstatements (applies in real and mock mode).
_LINT = [
    (r"\bban(s|ned|ning)?\b[^.]{0,40}\b(all|every|any)\b|\b(all|every)\b[^.]{0,30}\bban\b", "says the policy is a ban on all/every rental"),
    (r"\boutlaw|\bshut(s|ting)? down (all|every)|\beliminates? (all|every) (short|rental|home)", "says the policy outlaws or shuts down all rentals"),
    (r"\b(even|including|also)\b[^.]{0,50}owner[- ]occupied|owner[- ]occupied[^.]{0,40}\b(also|too) (hit|affected|capped|banned)",
     "claims owner-occupied rentals are affected (they are exempt)"),
]


def lint_text(text: str) -> list[str]:
    t = text.lower()
    return [why for pat, why in _LINT if re.search(pat, t)]


def _company(city: str) -> dict:
    try:
        return json.loads((ROOT / "company_profile.json").read_text())
    except Exception:  # noqa: BLE001
        return {}


_REWORD = [("Council should", "The council should"), ("council should", "the council should"), ("I've", "I have"),
           ("I'm", "I am"), ("doesn't", "does not"), ("don't", "do not"), ("can't", "cannot"), ("It's", "It is"),
           ("it's", "it is"), ("Please vote", "I ask you to vote"), ("should decide", "ought to decide")]


def safe_reword(text: str) -> str:
    """Light, meaning-preserving reword used when a paraphrase anchor fails lint."""
    out = text
    for a, b in _REWORD:
        out = out.replace(a, b)
    return out if out != text else "Put another way: " + text[0].lower() + text[1:]


def _vet_paraphrases(kept: list[Candidate], emit: Emit) -> list[Candidate]:
    """Lint paraphrase anchors (they are tested text too); reword safely on failure; drop if parent was refused."""
    ids = {c["id"] for c in kept}
    out: list[Candidate] = []
    for c in kept:
        a = c.get("anchor") or ""
        if not a.startswith("paraphrase_of:"):
            out.append(c)
            continue
        parent_id = a.split(":", 1)[1]
        if parent_id not in ids:
            emit(make_event("research", "warning", f"Dropped paraphrase {c['id']}: its parent was refused; noise floor defaults to 0.05"))
            continue
        parent = next(k for k in kept if k["id"] == parent_id)
        if lint_text(c["text"]):
            alt = safe_reword(parent["text"])
            if lint_text(alt) or alt == parent["text"]:
                emit(make_event("research", "warning", f"Dropped paraphrase {c['id']}: failed the truthfulness lint and no safe reword exists"))
                continue
            emit(make_event("research", "decision",
                            f"Claude decided to replace paraphrase {c['id']} with a light reword of {parent_id} because the generated paraphrase failed the truthfulness lint"))
            c = {**c, "text": alt}
        out.append(c)
    return out


def _judge(c: Candidate, v: dict | None, strict: bool) -> tuple[RedTeamVerdict, Candidate]:
    """Apply the model verdict + code lint to one candidate. Real mode fails closed."""
    if v is None:
        v = {"candidate_id": c["id"], "critiques": {}}
        if strict:
            v.update(verdict="reject", truthful=False, reasons=["held: no red-team verdict returned"])
        else:
            v.update(verdict="pass", truthful=True, reasons=["no model verdict; code lint only"])
    else:
        v = dict(v)
    verdict = v.get("verdict")
    if verdict not in ("pass", "revise", "reject"):
        if strict or verdict is not None:
            v["verdict"], v["truthful"] = "reject", False
            v["reasons"] = list(v.get("reasons", [])) + [f"held: missing or invalid verdict {verdict!r}"]
        else:
            v["verdict"] = "pass"
    if strict and v.get("truthful") is not True and v["verdict"] != "reject":
        v["verdict"], v["truthful"] = "reject", False
        v["reasons"] = list(v.get("reasons", [])) + ["held: model did not confirm the message is truthful"]
    v.setdefault("truthful", True)
    text = c["text"]
    if v["verdict"] == "revise":
        revised = (v.get("revised_text") or "").strip()
        if not revised:
            v["verdict"], v["truthful"] = "reject", False
            v["reasons"] = list(v.get("reasons", [])) + ["revise verdict without revised_text: rejected"]
        elif v.get("truthful", True):
            text = revised
    lint = lint_text(text)
    if lint:
        v["truthful"], v["verdict"] = False, "reject"
        v["reasons"] = list(v.get("reasons", [])) + [f"lint: {w}" for w in lint]
    elif text != c["text"]:
        c = {**c, "text": text}
    return v, c


def red_team(item: dict, candidates: list[Candidate], emit: Emit = lambda e: None) -> tuple[list[Candidate], list[RedTeamVerdict], list[dict]]:
    """Return (kept, verdicts, refused). Anchors are never refused. Untruthful or rejected messages are never tested."""
    tested = [c for c in candidates if not c.get("anchor")]
    user = json.dumps({
        "proposal": item["proposal"], "city": item["city"], "company_profile": _company(item["city"]),
        "personas": PERSONAS,
        "candidates": [{"id": c["id"], "text": c["text"], "dims": c["dims"]} for c in tested],
    }, indent=1)
    out = llm.call_json("redteam", llm.load_prompt("redteam"), user, key=item["id"], model=config.MODEL_MAIN, max_tokens=6000)
    by_id = {v["candidate_id"]: v for v in out.get("verdicts", []) if "candidate_id" in v}

    strict = not config.llm_mock()   # real mode fails closed: no verdict / bad verdict = held back
    verdicts: list[RedTeamVerdict] = []
    kept: list[Candidate] = []
    refused: list[dict] = []
    for c in candidates:
        if c.get("anchor"):
            verdicts.append({"candidate_id": c["id"], "verdict": "pass", "truthful": True,
                             "reasons": ["anchor: never refused"], "critiques": {}})
            kept.append(c)
            continue
        v, c = _judge(c, by_id.get(c["id"]), strict)
        verdicts.append(v)
        if not v.get("truthful", True) or v.get("verdict") == "reject":
            reason = "; ".join(v.get("reasons", [])) or "failed red-team"
            refused.append({"candidate_id": c["id"], "text": c["text"], "reason": reason,
                            "truthful": bool(v.get("truthful", True)), "dims": c.get("dims", {})})
            emit(make_event("research", "decision",
                            f"Claude decided to refuse {c['id']} (never tested) because {reason}",
                            {"candidate_id": c["id"], "text": c["text"], "reason": reason}))
        else:
            kept.append(c)

    kept = _vet_paraphrases(kept, emit)

    n_revised = sum(1 for v in verdicts if v.get("verdict") == "revise")
    emit(make_event("research", "progress",
                    f"Red-team: {len(kept)-len([c for c in kept if c.get('anchor')])} messages kept, {len(refused)} refused, {n_revised} revised",
                    {"refused": refused}))
    return kept, verdicts, refused
