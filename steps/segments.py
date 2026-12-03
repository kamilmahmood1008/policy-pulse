"""Research step 1: turn a Census-like demographics payload into survey/panel segments."""
from __future__ import annotations

from typing import Any

from contracts import Emit, make_event

# Tenure is NOT in the Census payload we get from Flashpoint `demographics`.
# Documented prior: renters are the majority of residents in dense urban cores like Austin 78701.
RENTER_SHARE_PRIOR = 0.60
TENURE_CAVEAT = (f"Tenure (renter/owner) is not in the demographics payload; assumed {int(RENTER_SHARE_PRIOR*100)}% renters / "
                 f"{100-int(RENTER_SHARE_PRIOR*100)}% owners as a prior for a dense urban area. Treat tenure shares as approximate.")
AGE_CAVEAT = "Age shares are of adults 18+ (under-18 excluded); the 18-34 band is built from the 18-24 and 25-34 Census buckets."
INCOME_CAVEAT = "Income shares are of households, not people; they are applied to respondents as a rough prior."


def _inner(demographics: dict) -> dict:
    """Accept either the inner dict or one wrapped in a 'demographics' key."""
    d = demographics.get("demographics") if isinstance(demographics.get("demographics"), dict) else demographics
    return d or {}


def _shares(parts: dict[str, float]) -> dict[str, float]:
    total = sum(parts.values()) or 1.0
    return {k: round(v / total, 3) for k, v in parts.items()}


def age_shares(d: dict) -> dict[str, float]:
    a = d.get("age", {})
    g = lambda k: float(a.get(k, 0) or 0)  # noqa: E731
    return _shares({
        "18-34": g("age18to24") + g("age25to34"),
        "35-54": g("age35to44") + g("age45to54"),
        "55+": g("age55to64") + g("age65to74") + g("age75andOver"),
    })


def income_shares(d: dict) -> dict[str, float]:
    i = d.get("income", {})
    g = lambda k: float(i.get(k, 0) or 0)  # noqa: E731
    low = sum(g(k) for k in ("lessThan10k", "_10kTo15k", "_15kTo25k", "_25kTo35k", "_35kTo50k", "_50kTo75k"))
    mid = g("_75kTo100k") + g("_100kTo150k")
    high = g("_150kTo200k") + g("_200kOrMore")
    return _shares({"<75k": low, "75-150k": mid, "150k+": high})


PRIOR_AGE = {"18-34": 0.30, "35-54": 0.34, "55+": 0.36}
PRIOR_INCOME = {"<75k": 0.40, "75-150k": 0.38, "150k+": 0.22}
MOCK_SOURCE = "MOCK fixture (Austin data)"
NO_DATA_SOURCE = "assumed prior (no demographics for this city)"
MOCK_CAVEAT = "MOCK MODE: age and income shares come from the Austin demographics fixture, not this city's census data."
NO_DATA_CAVEAT = "No zip code / demographics for this city: age and income shares are generic assumed priors, not census data."


def define_segments(demographics: dict, emit: Emit, mock: bool = False) -> list[dict]:
    """Return segments: {key, dimension, value, label, share, source, assumptions}. Shares sum to ~1 within a dimension.
    `mock=True` (mock demographics fixture) labels the source as a mock; empty demographics fall back to generic priors."""
    d = _inner(demographics or {})
    has_data = bool(d.get("age") or d.get("income"))
    tenure = {"renter": RENTER_SHARE_PRIOR, "owner": round(1 - RENTER_SHARE_PRIOR, 3)}
    if has_data:
        src = MOCK_SOURCE if mock else "census (ACS 5-year)"
        extra = [MOCK_CAVEAT] if mock else []
        ages, incs = age_shares(d), income_shares(d)
    else:
        src, extra, ages, incs = NO_DATA_SOURCE, [NO_DATA_CAVEAT], dict(PRIOR_AGE), dict(PRIOR_INCOME)
    dims = [("tenure", tenure, "assumed prior", [TENURE_CAVEAT]),
            ("age", ages, src, [AGE_CAVEAT] + extra),
            ("income", incs, src, [INCOME_CAVEAT] + extra)]
    segments = []
    for dim, shares, source, caveats in dims:
        for value, share in shares.items():
            segments.append({"key": f"{dim}={value}", "dimension": dim, "value": value,
                             "label": f"{dim}: {value}", "share": share, "source": source,
                             "assumptions": caveats})
    pop = d.get("age", {}).get("totalPopulation")
    emit(make_event("research", "progress",
                    f"Defined {len(segments)} segments (tenure, age, income) from demographics"
                    + (f" (population {pop:,})" if isinstance(pop, (int, float)) else ""),
                    {"segments": segments}))
    emit(make_event("research", "warning", TENURE_CAVEAT))
    for note in (MOCK_CAVEAT if has_data and mock else None, NO_DATA_CAVEAT if not has_data else None):
        if note:
            emit(make_event("research", "warning", note))
    return segments


def assumptions(segments: list[dict]) -> list[str]:
    seen: list[str] = []
    for s in segments:
        for a in s.get("assumptions", []):
            if a not in seen:
                seen.append(a)
    return seen


def build_panel_context(item: dict, segments: list[dict], demographics: dict) -> tuple[str, str]:
    """(context, objective) strings for the Flashpoint panel."""
    d = _inner(demographics)
    inc = d.get("income", {})
    parts = [f"Residents of {item['city']}.",
             f"Median household income about ${inc.get('medianHouseholdIncome', 'n/a'):,}." if isinstance(inc.get("medianHouseholdIncome"), (int, float)) else "",
             "Segment mix (adults): " + "; ".join(f"{s['label']} {s['share']:.0%}" for s in segments) + ".",
             "Include both renters and homeowners, across ages 18+ and all income bands, roughly in these proportions."]
    context = " ".join(p for p in parts if p)
    objective = (f"Measure how short-term-rental policy messages change support for a local proposal "
                 f"('{item['proposal']['title']}') among residents of {item['city']}, by renter/owner, age and income.")
    return context, objective
