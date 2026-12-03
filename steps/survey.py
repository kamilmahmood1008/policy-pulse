"""Research step 4: write the natural-language brief for Flashpoint `tool_survey`.

REAL-PLATFORM DESIGN (verified by the paid probe): Flashpoint's synthetic panel does NOT execute
randomization, rotation variables or display conditions; a 13-group rotation left every respondent
answering only the control block. So the brief is deliberately LINEAR: every candidate is shown to
EVERY respondent, unconditionally, each in its own block, in ONE fixed order (control c00 first, the
rest in a seeded shuffle). Position/fatigue effects are therefore possible and are acknowledged in
the analysis noise floor, not hidden.
"""
from __future__ import annotations

import random

import config
import llm
from contracts import Candidate

SCALE = "1 = strongly oppose, 2 = oppose, 3 = neutral, 4 = support, 5 = strongly support"


def _required_labels(cids: list[str]) -> list[str]:
    labels = ["baseline"]
    for c in cids:
        labels += [f"post_{c}"] + ([f"cred_{c}"] if config.SURVEY_ASK_CREDIBILITY else []) + [f"open_{c}"]
    return labels + ["concern", "d_tenure", "d_age", "d_income"]


DEMO_OPTIONS = {
    "d_tenure": ["renter", "owner"],
    "d_age": ["18-34", "35-54", "55+"],
    "d_income": ["<75k", "75-150k", "150k+"],
}
NEGATIVE_LINE = ("HARD CONSTRAINTS: no randomization, no display logic, no variables, no quotas, "
                 "and no screener questions that can terminate or disqualify a respondent. Every respondent "
                 "answers every question, in exactly the order written below.")


def fixed_order(candidates: list[Candidate], seed: int = 7) -> list[str]:
    """Candidate ids in the single fixed display order: c00 first, the rest in a seeded shuffle."""
    rest = sorted(c["id"] for c in candidates if c["id"] != "c00")
    random.Random(f"order-{seed}").shuffle(rest)
    return (["c00"] if any(c["id"] == "c00" for c in candidates) else []) + rest


def build_brief(item: dict, candidates: list[Candidate], segments: list[dict],
                messages_per_respondent: int = 0, purpose: str = "screen", seed: int = 7) -> str:
    """Deterministic LINEAR brief with exact question labels.

    `messages_per_respondent` is accepted for backward compatibility and ignored: every respondent
    sees every candidate. In real LLM mode, wording may be polished (labels are verified).
    """
    p = item["proposal"]
    by_id = {c["id"]: c for c in candidates}
    order = fixed_order(candidates, seed)
    lines = [
        f"Build and launch a survey for residents of {item['city']} about a local proposal ({purpose} round).",
        f"Proposal: {p['title']}. {p['summary']}",
        "",
        "Use plain, neutral, non-leading wording. Do not tell respondents which side any message is on.",
        f"All support questions use the same 5-point scale ({SCALE}).",
        NEGATIVE_LINE,
        f"The survey is one straight line of {len(order)} message blocks that EVERY respondent completes in full. "
        "Do not add a residency screener; if you add one anyway, it must never end the survey for anyone.",
        "",
        "QUESTION ORDER AND EXACT LABELS (keep the labels exactly as written):",
        f"1. [baseline] Before seeing any message: 'Based on what you know, how much do you support or oppose this proposal: {p['title']}?' Scale {SCALE}.",
        f"2. {len(order)} message blocks, in exactly this order: {', '.join(order)}. Each block is its own block, shown to "
        "every respondent, and contains in this order: the message text (displayed verbatim), then",
        "   - [post_<id>] 'After reading this, how much do you support or oppose the proposal?' same 5-point scale.",
    ] + ([
        "   - [cred_<id>] 'How believable is this message?' 1 = not at all believable ... 5 = completely believable.",
    ] if config.SURVEY_ASK_CREDIBILITY else []) + [
        "   - [open_<id>] Free text: 'What, if anything, bothered you about this message?'",
        "   Replace <id> with the message id (for example post_m03"
        + (", cred_m03" if config.SURVEY_ASK_CREDIBILITY else "") + ", open_m03).",
        "Keep the survey short: exactly these questions and nothing else (no intro questions, no attention checks).",
        "3. [concern] Free text: 'What is your biggest concern about this proposal, in your own words?'",
        "4. Demographics, single choice, options listed IN THIS ORDER (option 1 first):",
        f"   [d_tenure] 'Do you rent or own your home?' 1 = {DEMO_OPTIONS['d_tenure'][0]}, 2 = {DEMO_OPTIONS['d_tenure'][1]}.",
        f"   [d_age] age band: 1 = {DEMO_OPTIONS['d_age'][0]}, 2 = {DEMO_OPTIONS['d_age'][1]}, 3 = {DEMO_OPTIONS['d_age'][2]}.",
        f"   [d_income] household income band: 1 = {DEMO_OPTIONS['d_income'][0]}, 2 = {DEMO_OPTIONS['d_income'][1]}, 3 = {DEMO_OPTIONS['d_income'][2]}.",
        "",
        "MESSAGES (verbatim text; do not edit), in display order:",
    ]
    for cid in order:
        c = by_id[cid]
        tag = " (neutral control, always first)" if cid == "c00" else ""
        lines.append(f"- {cid}{tag}: {c['text']}")
    lines += ["", f"Required labels: {', '.join(_required_labels(order))}."]
    brief = "\n".join(lines)

    if not config.llm_mock():
        try:
            polished = llm.call_text("survey_design", llm.load_prompt("survey_design"), brief, model=config.MODEL_CHEAP, max_tokens=3000)
            if (all(l in polished for l in _required_labels(order)) and all(c["text"] in polished for c in candidates)
                    and NEGATIVE_LINE in polished):
                return polished
        except Exception:  # noqa: BLE001 - the deterministic brief is always valid
            pass
    return brief
