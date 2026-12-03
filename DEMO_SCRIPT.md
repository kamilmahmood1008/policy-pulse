# Demo script (3-4 minutes)

Persona: Maya, local policy lead at Hosthaven (fictional short-term rental company), 8 markets on the watchlist.
Before going on stage: run `.venv/bin/python -c "import agent; agent.reset_demo()"`, start the app, and open it once.
Everything below is mock mode: simulated signals, synthetic respondents, $0 real spend.

| Time | Click / show | Say |
|---|---|---|
| 0:00 | Page loads on **Tue Dec 1**. Map of 8 markets, all Watch or Low. One alert: Bar Harbor votes in 4 days. | "Policy teams don't want decks. They want to be told when something matters. This agent watches 8 markets every day and scores each one." |
| 0:30 | Alert card: Bar Harbor, "high urgency, low stakes", **Do now: no research spend**. | "It also knows when not to spend: Bar Harbor votes soon, but only 35 listings are at stake." |
| 0:50 | Expand **What drives each score**. | "Every score is explainable: stakes (policy severity x revenue exposure) plus pressure (stage, time to vote, momentum). Austin is 2 points short of High." |
| 1:10 | Click **Advance 1 day**. | "Next morning: Austin's cap lands on the council agenda, vote in 6 days. Social mentions triple." |
| 1:20 | Austin turns red: **URGENT: rose to Critical (53 -> 80)**. The agent starts investigating on its own; stepper runs. | "Critical plus a big exposure: triage funds a full investigation. In live mode this alert asks Maya to approve the spend first." |
| 1:50 | **Research ready** alert lands at the top. Scroll to **The answer**. | "It tested 14 messages on a synthetic Austin panel, refused the ones that misstated the policy, and found the lead message." |
| 2:30 | **Who can be moved, and by what**. | "Renters move on housing, homeowners on economics, high earners on local control. That's who to talk to and how. For testimony and coalitions, not targeting." |
| 3:00 | **Where to push**: hearing in 2 days, public comment in 5, sponsors' offices before the vote. Disclosure lines. | "And where to act, in deadline order, with legitimate channels only and a registration reminder on each." |
| 3:30 | Point at the chips: simulated signals, synthetic respondents. | "Everything is labeled. Synthetic results are for relative comparisons; the next step would be a real-people validation cohort, which the agent has planned but not bought." |

Fallbacks: if the map tiles do not load (no internet), turn on **Offline map** in the sidebar. If anything breaks, `V2_UI=0` shows the classic one-city page.
