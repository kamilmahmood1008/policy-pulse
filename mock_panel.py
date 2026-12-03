"""Deterministic synthetic respondent simulator with PLANTED effects (MOCK ONLY).

Used when MOCK_MODE is on so analysis/UI code can be developed and tested without paying.
Everything here is fake: results are labeled `_mock: True` and carry no real-world meaning.

Sign convention: `post_<cid>` is the respondent's 1-5 rating after the message; lift is
post - baseline (vs control). Planted effects are added to the latent baseline directly, i.e.
positive effect = the message moves the respondent toward the message's position.

Planted effects (points on the 1-5 scale, before noise):
  frame:     housing -> renters +0.55 / owners +0.15;  local_control -> owners +0.45 / renters +0.10;
             economic -> +0.10 (+0.20 more with a number);  neighborhood, fairness small
  messenger: local_host -> owners +0.30;  longtime_resident +0.15;  city_economist +0.10;
             company -> -0.25 and lower credibility
  amendment: owner-protective terms (grandfather, owner, small host, ...) help owners, keep renters
  n00 (negative control): about -0.55 (backfires);  p01 paraphrase = parent + small fixed noise.

REAL-PLATFORM BEHAVIOUR (verified by the paid probe): Flashpoint's synthetic panel does not execute
rotation/randomization, so every respondent answers EVERY candidate in ONE fixed order (control c00
first, the rest in the seeded order of steps.survey.fixed_order). The mock does the same.
`messages_per_respondent` is accepted for backward compatibility and IGNORED.

LABELED MOCK ARTIFACT: position/fatigue drift. A candidate shown at slot k (control = slot 0) gets
POSITION_DRIFT per slot subtracted from its post-support and slightly more noise
(NOISE_PER_SLOT), so later messages look a little worse than they are. This gives the analysis'
noise-floor logic something realistic to bite on; it is not a finding about any real message.
"""
from __future__ import annotations

import random
import re
from typing import Any

from steps.survey import fixed_order

SEGMENTS_AGE = ("18-34", "35-54", "55+")
SEGMENTS_INCOME = ("<75k", "75-150k", "150k+")

P_RENTER = 0.58
P_AGE = {"renter": (0.45, 0.35, 0.20), "owner": (0.15, 0.40, 0.45)}
P_INCOME = {"renter": (0.40, 0.38, 0.22), "owner": (0.12, 0.38, 0.50)}
BASE_SUPPORT = {"renter": 3.5, "owner": 2.4}

# effect tables: (renter, owner)
FRAME_FX = {"housing": (0.55, 0.15), "local_control": (0.10, 0.45), "economic": (0.10, 0.10),
            "neighborhood": (0.15, 0.20), "fairness": (0.10, 0.30)}
MESSENGER_FX = {"local_host": (0.05, 0.30), "longtime_resident": (0.15, 0.15),
                "city_economist": (0.10, 0.10), "company": (-0.25, -0.25)}
EVIDENCE_FX = {"number": (0.10, 0.10), "story": (0.12, 0.08), "comparison": (0.05, 0.05), "none": (0.0, 0.0)}
ASK_FX = {"reject": (-0.10, 0.10), "amend": (0.10, 0.10), "study": (0.05, 0.05)}
OWNER_TERMS = ("grandfather", "owner", "small host", "primary residence", "homestead", "registered",
               "exempt", "phase", "local host", "resident")
N00_EFFECT = (-0.55, -0.55)

THEMES = {
    "rent": ["It doesn't address rent increases, which is what actually hurts me.",
             "Nothing here convinces me rents will come down.",
             "I'm worried about rent going up no matter what the council does."],
    "noise": ["I still worry about noise and strangers in my building.",
              "This ignores party houses and noisy neighbors.",
              "Doesn't say how neighbors get protected from noise."],
    "property_rights": ["It's my property; the city shouldn't dictate how I use it.",
                        "Doesn't respect owners' property rights.",
                        "Felt like it was brushing past what owners are entitled to do."],
    "enforcement": ["Who is going to enforce this, and at what cost to taxpayers?",
                    "The city can't even enforce current rules.",
                    "Enforcement costs worry me more than the rental nights."],
    "small_hosts": ["Unfair to small hosts who rely on the income to keep their home.",
                    "Treats a family renting a spare unit like a big operator.",
                    "Doesn't distinguish small local hosts from investors."],
    "worker_housing": ["Where do local workers live? This doesn't touch that.",
                       "Doesn't explain how it helps workers afford housing.",
                       "Doesn't say whether housing for workers actually increases."],
}
CONCERN_THEMES = {"renter": ("rent", "worker_housing", "noise"),
                  "owner": ("property_rights", "small_hosts", "enforcement")}
THEME_W = {"renter": (0.45, 0.30, 0.25), "owner": (0.40, 0.35, 0.25)}
POSITION_DRIFT = 0.015   # support points lost per display slot (mock-only fatigue artifact)
NOISE_PER_SLOT = 0.008   # extra noise sd per display slot
CORP_NOTE = "Sounds like a company pitch, not a neighbor. "


def _norm_candidate(c: dict) -> dict:
    return {"id": c["id"], "kind": c.get("kind", "message"), "text": c.get("text", ""),
            "dims": c.get("dims") or {}, "anchor": c.get("anchor")}


def _tuple_add(a: tuple[float, float], b: tuple[float, float]) -> tuple[float, float]:
    return (a[0] + b[0], a[1] + b[1])


def _own_effect(c: dict) -> tuple[float, float]:
    """(renter, owner) planted effect from the candidate's dims and text."""
    if c["id"] == "n00" or c["anchor"] == "negative_control":
        return N00_EFFECT
    if c["id"] == "c00" or c["anchor"] == "control":
        return (0.0, 0.0)
    d = c["dims"]
    fx = (0.0, 0.0)
    fx = _tuple_add(fx, FRAME_FX.get(d.get("frame"), (0.0, 0.0)))
    fx = _tuple_add(fx, MESSENGER_FX.get(d.get("messenger"), (0.0, 0.0)))
    fx = _tuple_add(fx, EVIDENCE_FX.get(d.get("evidence"), (0.0, 0.0)))
    fx = _tuple_add(fx, ASK_FX.get(d.get("ask"), (0.0, 0.0)))
    text = c["text"].lower()
    if d.get("frame") == "economic" and (d.get("evidence") == "number" or re.search(r"\d", text)):
        fx = _tuple_add(fx, (0.20, 0.20))
    if c["kind"] == "amendment":
        k = min(3, sum(t in text for t in OWNER_TERMS))
        fx = _tuple_add(fx, (0.10, 0.10 + 0.20 * k))  # owner-protective terms help owners, renters keep
    return fx


def _credibility_base(c: dict) -> float:
    d, t = c["dims"], 3.4
    if c["id"] == "n00" or c["anchor"] == "negative_control":
        return 2.4
    t += {"company": -0.6, "local_host": 0.3, "longtime_resident": 0.3, "city_economist": 0.25}.get(
        d.get("messenger"), 0.0)
    t += 0.2 if d.get("evidence") == "number" else 0.0
    return t


class _Effects:
    """Resolves effect + credibility per candidate; paraphrases copy their parent plus fixed noise."""

    def __init__(self, cands: list[dict], seed: int):
        self.by_id = {c["id"]: c for c in cands}
        self.seed = seed
        self.cache: dict[str, tuple[float, float, float]] = {}

    def get(self, cid: str) -> tuple[float, float, float]:
        if cid in self.cache:
            return self.cache[cid]
        c = self.by_id[cid]
        anchor = c["anchor"] or ""
        if anchor.startswith("paraphrase_of:") and anchor.split(":", 1)[1] in self.by_id:
            parent = self.get(anchor.split(":", 1)[1])
            rng = random.Random(f"{self.seed}-para-{cid}")
            out = (parent[0] + rng.gauss(0, 0.04), parent[1] + rng.gauss(0, 0.04),
                   parent[2] + rng.gauss(0, 0.05))
        else:
            r, o = _own_effect(c)
            out = (r, o, _credibility_base(c))
        self.cache[cid] = out
        return out


def _choice(rng: random.Random, options: tuple, weights: tuple) -> Any:
    return rng.choices(options, weights=weights, k=1)[0]


def _open_text(rng: random.Random, tenure: str, cand: dict) -> str:
    """Themed text driven by segment and the candidate's weaknesses."""
    themes, weights = CONCERN_THEMES[tenure], list(THEME_W[tenure])
    d = cand["dims"]
    if d.get("frame") == "economic" and d.get("evidence") in (None, "none"):
        weights[0] += 0.2  # vague economic claims leave rent worries unanswered
    if d.get("ask") == "reject" and tenure == "owner":
        weights[2] += 0.15
    theme = _choice(rng, themes, tuple(weights))
    note = CORP_NOTE if d.get("messenger") == "company" and rng.random() < 0.6 else ""
    if cand["id"] == "n00":
        note = "Irrelevant and a bit annoying. "
    return note + rng.choice(THEMES[theme])


def _clip(x: float) -> int:
    return int(min(5, max(1, round(x))))


def simulate_panel(candidates: list[dict], n: int, seed: int = 7,
                   messages_per_respondent: int = 0) -> list[dict]:
    """Simulate n respondents; each answers EVERY candidate in one fixed order, control first.

    `messages_per_respondent` is accepted but ignored (the real platform shows everything).
    """
    rng = random.Random(seed)
    cands = [_norm_candidate(c) for c in candidates]
    if not any(c["id"] == "c00" for c in cands):
        cands.append({"id": "c00", "kind": "message", "text": "Neutral description of the proposal.",
                      "dims": {}, "anchor": "control"})
    fx = _Effects(cands, seed)
    order = fixed_order(cands)
    by_id = fx.by_id
    records: list[dict] = []
    for i in range(n):
        tenure = "renter" if rng.random() < P_RENTER else "owner"
        age = _choice(rng, SEGMENTS_AGE, P_AGE[tenure])
        income = _choice(rng, SEGMENTS_INCOME, P_INCOME[tenure])
        latent = (BASE_SUPPORT[tenure] + {"18-34": 0.15, "35-54": 0.0, "55+": -0.1}[age]
                  + {"<75k": 0.1, "75-150k": 0.0, "150k+": -0.15}[income] + rng.gauss(0, 0.7))
        susceptibility = max(0.3, 1 + rng.gauss(0, 0.3))
        record: dict[str, Any] = {
            "respondent_id": f"mock-r{i:03d}",
            "persona": {"tenure": tenure, "age_band": age, "income_band": income},
            "segment_keys": {"tenure": tenure, "age": age, "income": income},
            "baseline": _clip(latent + rng.gauss(0, 0.35)),
            "exposures": [], "post": {}, "credibility": {}, "open_ended": {},
            "_mock": True,
        }
        for slot, cid in enumerate(order):
            r_fx, o_fx, cred = fx.get(cid)
            effect = (r_fx if tenure == "renter" else o_fx) * susceptibility
            record["post"][cid] = _clip(latent + effect - POSITION_DRIFT * slot
                                        + rng.gauss(0, 0.55 + NOISE_PER_SLOT * slot))
            record["credibility"][cid] = _clip(cred + rng.gauss(0, 0.8))
            record["open_ended"][cid] = _open_text(rng, tenure, by_id[cid])
            record["exposures"].append(cid)
        concern_theme = _choice(rng, CONCERN_THEMES[tenure], THEME_W[tenure])
        record["biggest_concern"] = rng.choice(THEMES[concern_theme])
        records.append(record)
    return records


def records_to_raw(records: list[dict], panel_id: str = "mock-panel") -> dict:
    """Serialize canonical records to the assumed raw panel-run shape (for parser round-trip tests)."""
    out = []
    for r in records:
        sk = r["segment_keys"]
        data: dict[str, Any] = {"baseline": str(r["baseline"])}
        for cid in r["exposures"]:
            data[f"post_{cid}"] = str(r["post"][cid])
            data[f"cred_{cid}"] = str(r["credibility"][cid])
            data[f"open_{cid}"] = r["open_ended"][cid]
        data["concern"] = r["biggest_concern"]
        data["d_tenure"], data["d_age"], data["d_income"] = sk["tenure"], sk["age"], sk["income"]
        out.append({"respondent_id": r["respondent_id"], "panel_id": panel_id, "status": "completed",
                    "persona": r["persona"], "data": data})
    return {"panel_id": panel_id, "status": "completed", "respondents": out}
