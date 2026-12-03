"""ENTRY POINTS: where and how the policy team can legitimately make its case before the vote.

Fully code-built from the proposal's process info (body, committee, hearing, comment deadline,
amendment window) plus the research answer and constituency cards. No LLM call, so mock and real mode
behave the same.

Guardrails (enforced by `check`):
  * legitimate advocacy only: public comment, testimony, meetings with offices, coalitions, data offers;
  * audiences are ROLES ("the sponsors' offices"), never a named official, never a "swing vote" label;
  * every entry point carries a disclosure line (lobbyist registration may apply; confirm with counsel);
  * no astroturfing, fake grassroots, undisclosed paid speakers, or targeting of individuals.
"""
from __future__ import annotations

import re
from datetime import date

FORBIDDEN = ("astroturf", "fake grassroots", "pose as", "posing as", "undisclosed", "pressure their family",
             "voter file", "dox", "swing vote", "bribe", "anonymous accounts", "bot")
DEFAULT_DISCLOSURE = "Paid advocacy may require lobbyist registration; confirm with counsel before acting."


def _days(d: str | None, as_of: str) -> int | None:
    if not d:
        return None
    return (date.fromisoformat(d) - date.fromisoformat(as_of)).days


def _pretty(d: str | None) -> str:
    if not d:
        return ""
    x = date.fromisoformat(d)
    return f"{x:%b} {x.day}"


def _answer(run: dict) -> tuple[str, str | None, str | None, bool]:
    cands = {c["id"]: c for c in (run.get("research") or {}).get("candidates", [])}
    cands.update({c["id"]: c for c in (run.get("improve") or {}).get("amendments", []) or []})
    rec = ((run.get("improve") or {}).get("recommendation") or {})
    fins = (run.get("analysis") or {}).get("finalists") or []
    mid = rec.get("recommended_message_id") or (fins[0]["candidate_id"] if fins else None)
    msg = (cands.get(mid) or {}).get("text", "")
    am_id = rec.get("recommended_amendment_id")
    recommended = bool(am_id)
    if not am_id:   # fall back to the best tested amendment as a reserve compromise
        comp = [c for c in (run.get("improve") or {}).get("comparison", []) or [] if str(c.get("candidate_id", "")).startswith("a")]
        comp.sort(key=lambda c: -(c.get("lift_overall") or 0))
        am_id = comp[0]["candidate_id"] if comp else None
    am = (cands.get(am_id) or {}).get("text") if am_id else None
    objs = (run.get("analysis") or {}).get("top_objections") or []
    return msg, am, (objs[0]["theme"] if objs else None), recommended


def plan(item: dict, run: dict | None, cons: list[dict], as_of: str) -> list[dict]:
    """Ranked entry points for one market (soonest real deadline first, then leverage)."""
    prop = item.get("proposal") or {}
    proc = prop.get("process") or {}
    disc = proc.get("disclosure") or DEFAULT_DISCLOSURE
    body = proc.get("body") or "the council"
    msg, am, objection, am_recommended = _answer(run or {})
    am_ask = (("Support the amendment: " + am) if am_recommended else
              ("Lead with the tested message; if the council wants a compromise, propose: " + am)) if am else None
    movable = sorted([c for c in cons if c.get("movability") in ("most movable", "movable")],
                     key=lambda c: -c.get("best_lift", 0))
    mov_names = ", ".join(c["label"] for c in movable[:3]) or "no segment clearly"
    eps: list[dict] = []

    if proc.get("public_comment_deadline"):
        eps.append({"kind": "public_comment", "title": "Submit written public comment",
                    "audience": f"{body} (public record)", "when": proc["public_comment_deadline"],
                    "ask": am_ask or "State the company's position and offer data.",
                    "why": (f"Lead with the tested message: “{msg[:140]}”" if msg else
                            "Written comment is on the public record and read by staff.")})
    if proc.get("hearing_date"):
        eps.append({"kind": "testimony", "title": f"Testify at the {proc.get('committee') or body} hearing",
                    "audience": f"{proc.get('committee') or body} members (public hearing)", "when": proc["hearing_date"],
                    "ask": "Invite hosts who want to speak to sign up; speakers state their affiliation with the company.",
                    "why": (f"The message moved {mov_names} most in the synthetic panel; testimony should answer "
                            f"the top objection ({objection}) directly." if objection else
                            "Hearings are where amendments get raised.")})
    if prop.get("vote_date"):
        eps.append({"kind": "office_meeting", "title": "Meet the sponsors' offices about a compromise",
                    "audience": "Sponsoring council members' staff (roles only)",
                    "when": prop.get("vote_date"),
                    "ask": (f"Walk through the amendment as a response to {objection or 'their stated concern'}: {am}"
                            if am else "Ask what change would address their concern; bring registration data."),
                    "why": proc.get("amendment_window") or "Amendments are negotiated with sponsors before the vote."})
    eps.append({"kind": "coalition", "title": "Coordinate with groups that share the concern",
                "audience": "Local host and small-owner associations; neighborhood groups focused on enforcement",
                "when": prop.get("vote_date"),
                "ask": "Share the research summary (labeled synthetic) and agree on one compromise to back publicly.",
                "why": "Coalition statements carry more weight than a single company; members speak for themselves."})
    eps.append({"kind": "data_offer", "title": "Offer compliance and registration data to city staff",
                "audience": "City staff drafting the ordinance", "when": proc.get("public_comment_deadline") or prop.get("vote_date"),
                "ask": "Offer aggregated listing counts and a registration-sharing pilot (no guest or host personal data).",
                "why": "Enforcement concerns are easier to resolve with data than with arguments."})

    for i, e in enumerate(eps):
        e["days_left"] = _days(e.get("when"), as_of)
        e["disclosure"] = disc
        e["id"] = f"ep{i + 1:02d}"
    order = {"public_comment": 0, "testimony": 1, "office_meeting": 2, "coalition": 3, "data_offer": 4}
    eps = [e for e in eps if e["days_left"] is None or e["days_left"] >= 0]   # drop missed deadlines
    eps.sort(key=lambda e: (e["days_left"] if e["days_left"] is not None else 999, order[e["kind"]]))
    for i, e in enumerate(eps, start=1):
        e["rank"] = i
    problems = check(eps)
    if problems:
        raise ValueError(f"entry point guardrail violated: {problems}")
    return eps


def check(eps: list[dict]) -> list[str]:
    """Return guardrail violations (empty list = clean)."""
    out = []
    for e in eps:
        text = " ".join(str(e.get(k, "")) for k in ("title", "audience", "ask", "why")).lower()
        for w in FORBIDDEN:
            if re.search(rf"\b{re.escape(w)}\b", text):
                out.append(f"{e.get('id')}: forbidden tactic '{w}'")
        if not e.get("disclosure"):
            out.append(f"{e.get('id')}: missing disclosure")
        if re.search(r"\b(?i:councilmember|council member|mayor|commissioner)\s+[A-Z][a-z]+", " ".join(
                str(e.get(k, "")) for k in ("audience", "ask", "why"))):
            out.append(f"{e.get('id')}: names an individual official")
    return out
