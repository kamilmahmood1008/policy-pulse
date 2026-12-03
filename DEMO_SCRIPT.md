# Demo script (3-4 minutes)

Hosthaven is a fictional short-term rental company with 8 markets on its watchlist.

**Before going on stage:** reboot the hosted app from the Streamlit Cloud dashboard (or run locally after `.venv/bin/python -c "import agent; agent.reset_demo()"`), then open it once. The hosted app's clock and approvals are shared by every visitor, so a reboot puts Scenario back on Dec 2 with Austin researched. Everything is mock mode: $0 real spend.

| Time | Click / show | Say |
|---|---|---|
| 0:00 | App opens on **Live**. Map of 8 real markets, ranked list, live monitoring card. | "This agent watches city councils and local news for a policy team: 8 real markets, real Legistar records and news, each scored on a transparent risk index." |
| 0:30 | **Good news · thank-you outreach**: the Nashville card. Point at the bill number, the role-only contact, the disclosure line, **Approve & queue**. | "It plays offence too. Nashville passed a rule that works for hosts; the agent found who acted in the public record and drafted a short, disclosed thank-you. Nothing is sent without approval." |
| 1:00 | Switch to **Scenario**. Map: Austin red (Critical 80), Bar Harbor in the alerts. | "Now a fictional week, so you can see the full loop. Austin's 90-night cap lands on the agenda, vote in 6 days." |
| 1:15 | Alerts: Austin **Research ready**; Bar Harbor **Watching**. | "Triage decides what is worth money. Bar Harbor votes sooner, but little is at stake, so no research spend. Austin gets a full investigation." |
| 1:30 | Click **Open** on Austin. **What happened**, then **Recommendation**: the plan, lead message, who says it and where. | "The answer in one sentence: amend, don't oppose; longtime residents make the housing case at the Dec 4 hearing and in written comment." |
| 2:00 | **Next step · check with real people**: the 3 statements, the quote, the agent's bet. | "Synthetic people rule out weak messages cheaply; real people pick the winner. The agent recorded its prediction first, and nothing is bought until a person approves." |
| 2:30 | **Action plan before the Dec 8 vote** and **Who to win over**. | "Where to act, in deadline order, legitimate channels only. Renters move on housing, homeowners on economics." |
| 3:00 | **How the agent got here**: chart, then open steps 2, 5 and 6. | "Every step is traceable: the budget it approved, 14 messages drafted, 3 refused for misstating the policy, 11 tested on the panel against a measured noise floor." |
| 3:30 | Point at the "synthetic respondents" labels. | "Everything is labelled. Synthetic results are relative comparisons, not polls." |

**To show the agent reacting live:** open the sidebar (top left), click **Reset demo** (back to Dec 1, Austin at 53), then **Advance 1 day**: Austin rises to Critical and the agent researches it on its own.

**Fallback:** if the hosted app is slow or on a strange date, run it locally (`.venv/bin/streamlit run app.py`). If anything breaks, `V2_UI=0` shows the classic one-city page.
