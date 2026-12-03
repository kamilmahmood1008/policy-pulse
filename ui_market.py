"""Pure builders for the scenario's market page (no Streamlit here, so they are easy to test).

    summary(item, risk_row, alloc)      -> "what happened" bullets for one market
    actions(run, entry_points, view)    -> the short numbered "what to do now" list
    trace(run, item, risk_row)          -> "how the agent got here": one dict per step, with numbers
"""
from __future__ import annotations

import re
from typing import Any

ANCHORS = {"c00", "n00", "p01"}
OUTCOME = {"research_now": "Research now", "light_research": "Light research", "keep_monitoring": "Keep watching"}


def _g(d: Any, *path, default=None):
    for p in path:
        if isinstance(d, dict):
            d = d.get(p)
        elif isinstance(d, list) and isinstance(p, int) and -len(d) <= p < len(d):
            d = d[p]
        else:
            return default
    return default if d is None else d


def _money(x) -> str:
    try:
        return f"${float(x):.2f}"
    except (TypeError, ValueError):
        return "$0.00"


def _short(text: str, n: int = 140) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "…"


def _first_sentence(text: str) -> str:
    """First sentence only (the full justification is in the trace's triage step)."""
    m = re.match(r"(.+?[.!?])(\s|$)", " ".join(str(text).split()))
    return m.group(1) if m else str(text)


def _driver(s: str) -> str:
    return str(s).rsplit(" (+", 1)[0]


# --------------------------------------------------------------------------- #
def summary(item: dict, risk_row: dict | None, alloc: dict | None) -> list[str]:
    """3-5 plain bullets: what is proposed, where the process is, what the signals say, why it matters."""
    p = item.get("proposal") or {}
    out = []
    if p.get("summary"):
        out.append(f"**The proposal:** {p['summary']}")
    status = p.get("status")
    days = item.get("days_to_vote") if item.get("days_to_vote") is not None else _g(risk_row, "days_to_vote")
    when = (f"Vote in {days} day{'s' if days != 1 else ''}" if isinstance(days, int) and days >= 0 else "No vote date yet")
    out.append(f"**Where it stands:** {status + '. ' if status else ''}{when}.")
    sig = item.get("signals") or {}
    bits = [str(sig[k]["summary"]).rstrip(".") for k in ("agenda", "news", "social")
            if isinstance(sig.get(k), dict) and sig[k].get("summary")]
    if bits:
        out.append("**What the agent saw:** " + "; ".join(bits) + ".")
    if risk_row:
        drivers = ", ".join(_driver(d).lower() for d in (risk_row.get("drivers") or [])[:3])
        delta = risk_row.get("delta")
        moved = f" (up {delta} since yesterday)" if isinstance(delta, int) and delta > 0 else ""
        out.append(f"**Risk:** {risk_row.get('tier')} at {risk_row.get('score')}/100{moved}"
                   + (f", driven by {drivers}." if drivers else "."))
    if alloc and alloc.get("outcome"):
        out.append(f"**Agent's call:** {OUTCOME.get(alloc['outcome'], alloc['outcome'])}"
                   + (f" ({_money(alloc.get('approved_usdc'))} budget)" if alloc.get("approved_usdc") else "")
                   + (f". {_first_sentence(alloc['justification'])}" if alloc.get("justification") else "."))
    return out


# --------------------------------------------------------------------------- #
def actions(run: dict, entry_points: list[dict], view: dict | None) -> list[dict]:
    """Numbered recommendations: lead message, top channels, compromise fallback. Each {title, detail, when}."""
    out: list[dict] = []
    rec = (view or {}).get("recommended") or {}
    if rec.get("text"):
        out.append({"title": "Lead with the strongest tested message",
                    "detail": f"“{_short(rec['text'], 170)}” ({rec.get('lift_label', '')} vs neutral, synthetic respondents)",
                    "when": "In every channel below"})
    for e in (entry_points or [])[:3]:
        out.append({"title": e.get("title", ""), "detail": f"{e.get('audience', '')}: {_short(e.get('ask', ''), 170)}",
                    "when": e.get("when_text") or e.get("when") or ""})
    am = (view or {}).get("amendment") or {}
    if am.get("text"):
        tested = am.get("status") != "not_tested"
        out.append({"title": "Hold a compromise in reserve" if tested else "Hold a compromise in reserve (untested)",
                    "detail": _short(am["text"], 170) + (f" ({am.get('status_label', '')})" if am.get("status_label") else ""),
                    "when": "Only if the council demands a compromise"})
    return out


# --------------------------------------------------------------------------- #
def _event(run: dict, pattern: str) -> str | None:
    for ev in run.get("events") or []:
        m = ev.get("message", "")
        if re.search(pattern, m):
            return m
    return None


def trace(run: dict, item: dict, risk_row: dict | None) -> list[dict]:
    """Steps the agent took for this market, in order. Each {title, headline, detail: [str]}.
    Every number comes from the saved run; nothing is recomputed or invented here."""
    res, an, imp = run.get("research") or {}, run.get("analysis") or {}, run.get("improve") or {}
    alloc = run.get("allocation") or {}
    rounds = res.get("rounds") or []
    mock_panel = run.get("mock_mode", True) and not run.get("replay_of_real_run")
    panel = "synthetic respondents" if mock_panel else "Flashpoint synthetic respondents"
    steps: list[dict] = []

    # 1. watch
    sig = (item.get("signals") or {})
    news = _g(sig, "news", "count")
    social = _g(sig, "social", "volume_multiple")
    seen = [x for x in (_g(sig, "agenda", "summary"),
                        f"{news} news stories" if news is not None else None,
                        f"social volume {social}x normal" if social is not None else None) if x]
    steps.append({"title": "Watched the market",
                  "headline": (f"Risk {risk_row['tier']} {risk_row['score']}/100" if risk_row else "Signals collected"),
                  "detail": seen + [f"Score drivers: {', '.join(_driver(d) for d in (risk_row or {}).get('drivers', [])[:4])}"]
                  if risk_row and risk_row.get("drivers") else seen})

    # 2. triage
    steps.append({"title": "Decided whether to spend research budget",
                  "headline": f"{OUTCOME.get(alloc.get('outcome'), alloc.get('outcome', '?'))}, {_money(alloc.get('approved_usdc'))} approved",
                  "detail": [x for x in (alloc.get("justification"), alloc.get("decision_at_stake") and
                                         f"Decision at stake: {alloc['decision_at_stake']}") if x]})

    # 3. audience
    segs = res.get("segments_defined") or []
    seg_ev = _event(run, r"^Defined \d+ segments")
    steps.append({"title": "Defined the audience",
                  "headline": f"{len(segs)} segments (renters/owners, age, income)",
                  "detail": [x for x in (seg_ev, *(res.get("assumptions") or [])[:2]) if x]})

    # 4. draft + red-team
    r1 = set((rounds[0].get("candidate_ids") if rounds else []) or [])
    drafted = [c for c in res.get("candidates") or [] if c.get("kind") == "message" and c.get("id") not in ANCHORS
               and not str(c.get("id", "")).startswith("r")]
    refused = res.get("refused") or []
    verdicts = [v.get("verdict") for v in res.get("redteam") or [] if v.get("candidate_id") in {c["id"] for c in drafted}]
    n_revised = sum(1 for v in verdicts if v == "revise")
    steps.append({"title": "Drafted messages",
                  "headline": f"{len(drafted) + len(refused)} messages across frames and messengers, "
                              "plus 3 reference messages",
                  "detail": ["Reference messages: a neutral description (defines zero), a deliberately weak "
                             "message (should backfire) and a reworded copy (measures noise)."]
                  + [f"{c['id']}: {_short(c.get('text', ''), 120)}" for c in drafted[:6]]
                  + ([f"…and {len(drafted) - 6} more"] if len(drafted) > 6 else [])})
    steps.append({"title": "Red-teamed for truthfulness",
                  "headline": f"{len(refused)} refused for misstating the policy, {n_revised} revised, "
                              f"{len(drafted)} kept",
                  "detail": [f"Refused “{_short(r.get('text', ''), 110)}”: {_short(r.get('reason', ''), 160)}"
                             for r in refused]})

    # 5. survey rounds
    for i, rd in enumerate(rounds):
        ids = [c for c in rd.get("candidate_ids") or [] if c not in ANCHORS]
        nf = _g(rd, "anchors", "noise_floor")
        if i == 0:
            title, head = "Surveyed the panel", f"{len(ids)} messages tested on {rd.get('n')} {panel}"
        else:
            promoted = [c for c in ids if c in r1]
            new = [c for c in ids if c not in r1]
            title = "Refined the best messages"
            head = (f"Rewrote the top {len(promoted)} messages against the top objections into {len(new)} new variants; "
                    f"re-tested on {rd.get('n')} respondents")
        best = sorted(((cid, v.get("lift_overall", 0)) for cid, v in (rd.get("results") or {}).items()
                       if cid not in ANCHORS), key=lambda x: -x[1])[:3]
        steps.append({"title": title, "headline": head,
                      "detail": ([f"Noise floor ±{nf:.2f} pts (differences smaller than this are ignored)"] if nf else [])
                      + [f"{cid}: {lift:+.2f} pts vs neutral" for cid, lift in best]
                      + [f"Planned Flashpoint cost {_money(rd.get('spend_planned_usdc'))} (survey build, panel run, "
                         "answers fetch)"]})

    # 6. analysis
    objs = an.get("top_objections") or []
    pers = an.get("persuadable_segments") or []
    steps.append({"title": "Analyzed what moves people",
                  "headline": (f"Top objection: {objs[0]['theme']}" if objs else "Analysis complete")
                  + (f"; {len(pers)} persuadable segments" if pers else ""),
                  "detail": [f"Objection: {o['theme']} ({o.get('share', 0):.0%} of coded objections)" for o in objs[:3]]
                  + [f"Persuadable: {p['segment']} (best message {p['best_candidate_id']}, {p['best_lift']:+.2f})"
                     for p in pers[:3]]})

    # 7. amendments
    ams = imp.get("amendments") or []
    if ams:
        rt = imp.get("retest") or {}
        steps.append({"title": "Drafted and tested compromise amendments",
                      "headline": f"{len(ams)} amendments targeting “{imp.get('target_objection', '')}”"
                                  + (f"; re-tested on {rt.get('n')} respondents" if rt.get("n") else "; not re-tested"),
                      "detail": [f"{a['id']}: {_short(a.get('text', ''), 140)}" for a in ams]
                      + ([_short(_g(imp, "recommendation", "text", default=""), 240)] if _g(imp, "recommendation", "text") else [])})

    # 8. cost
    planned = run.get("spend_planned_usdc")
    steps.append({"title": "Kept the cost in check",
                  "headline": (f"{_money(planned)} of {_money(alloc.get('approved_usdc'))} budget used"
                               if mock_panel and planned else f"Spent {_money(run.get('spend_usdc'))}"),
                  "detail": [f"Budget approved at triage: {_money(alloc.get('approved_usdc'))}",
                             "Every paid call is logged; cached results are reused for free."]})
    return steps


# --------------------------------------------------------------------------- #
# Recommendation wording (plain language for the market page)
# --------------------------------------------------------------------------- #
MESSENGER = {"longtime_resident": "Longtime local residents", "local_host": "Local hosts",
             "city_economist": "A local economist", "company": "The company"}
FRAME_CASE = {"housing": "housing-affordability", "economic": "local-economy", "local_control": "local-control",
              "neighborhood": "neighborhood", "fairness": "fairness"}
CHANNEL = {"testimony": "the committee hearing", "public_comment": "written public comment",
           "office_meeting": "meetings with council offices", "data_offer": "data shared with city staff",
           "coalition": "coalition statements"}


def candidate(run: dict, cid: str | None) -> dict:
    return next((c for c in _g(run, "research", "candidates", default=[]) or [] if c.get("id") == cid), {})


def messenger(run: dict, cid: str | None) -> str:
    return MESSENGER.get(_g(candidate(run, cid), "dims", "messenger"), "Supporters who share this view")


def channels(entry_points: list[dict], n: int = 2) -> list[dict]:
    """Where the message gets delivered: dated public channels first (hearing, written comment)."""
    pref = [e for e in entry_points or [] if e.get("kind") in ("testimony", "public_comment")]
    return (pref or list(entry_points or []))[:n]


def strategy(run: dict, item: dict, view: dict, entry_points: list[dict], short_date) -> str:
    """One sentence: what to ask for, who makes which case, where and when, and what to hold back."""
    rec = (view or {}).get("recommended") or {}
    dims = candidate(run, rec.get("id")).get("dims") or {}
    title = (_g(item, "proposal", "name") or _g(item, "proposal", "title", default="proposal") or "proposal")
    title = title[0].lower() + title[1:] if title[:2] != title[:2].upper() else title
    ask = {"amend": f"Ask the council to amend the {title} rather than vote it down",
           "reject": f"Ask the council to vote no on the {title}",
           "study": f"Ask the council to delay the {title} for a study"}.get(dims.get("ask"),
                                                                          f"Respond to the {title}")
    who = MESSENGER.get(dims.get("messenger"), "supporters").lower()
    case = FRAME_CASE.get(dims.get("frame"))
    out = ask + (f", with {who} making the {case} case." if case else ".")
    ch = channels(entry_points)
    if ch:
        out += " Deliver it " + " and ".join(
            f"{'at' if e.get('kind') == 'testimony' else 'in'} {CHANNEL.get(e.get('kind'), e.get('title', '').lower())}"
            f" ({short_date(e.get('when'))})" for e in ch) + "."
    am = (view or {}).get("amendment") or {}
    if am.get("text"):
        out += (" Offer the compromise amendment alongside it." if am.get("status") == "better"
                else " Keep the compromise amendment in reserve.")
    return out
