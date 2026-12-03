# fixer-research notes

Findings done: 1, 6 (round-1 refusal), 9, 10 (p01), 16, 17, 18, 22 (research side), 24.
- research.py: refuses (warning + empty ResearchResult, no paid call) if approved < ROUND_COST; zero-record panel stops all paid calls (`stopped_reason: zero_records`, `warning`); `promote()` returns [] when no positive above-noise candidate (no fallback) and refine is skipped; refine gate `planned + 2*ROUND_COST + DECK_COST <= approved`; `spend_planned_usdc` on ResearchResult and each round; demographics skipped when city has no zip.
- redteam.py: `_judge` fails closed in real mode (missing/invalid verdict, truthful not confirmed => reject); revise needs revised_text and it is re-linted; `_vet_paraphrases` lints p01, falls back to `safe_reword(parent)`.
- stats.py: noise floor = max(gap, 0.05, 2*SE of paraphrase-vs-parent gap); anchors gain `noise_floor_se`, `indicative` (n<60); objections have `share_basis: "coded_objections"`.
- segments.py: `define_segments(demographics, emit, mock=False)`; mock source "MOCK fixture (Austin data)"; empty demographics use generic priors.
- Austin mock run at 3.55: 3 refusals, refine round runs. At 2.20 no refine.
