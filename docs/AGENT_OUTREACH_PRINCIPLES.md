# Agent outreach principles

How Policy Pulse reaches out to public officials, and what it will never do. Written 2026-12-03 from the research
listed at the end. The code enforces the rules marked **[checked]** (`steps/outreach.py::check`); the rest are
instructions in `prompts/outreach.md` and the approval step.

## Why the agent does outreach at all
Most markets are quiet most of the time. A policy team that only shows up to oppose things is a team officials hear
from only when something is wrong. When a quiet market does something that works for hosts and neighbours, the agent
proposes a short, honest note to the office that did it, so the relationship exists before the next fight.

## 1. When to reach out
- **Trigger on a public, concluded action.** A passed ordinance, resolution, permit decision or published report from
  the public record (Legistar, council minutes) or reputable local news. Not on rumours, social posts or pending votes.
  **[checked: the draft cites a public-record source URL]**
- **Low-risk markets only, from this path.** Threat markets go through research and the action plan instead. Outreach
  here is relationship work: thanks, information offers, meeting requests.
- **One message per office per action.** No sequences, no drip campaigns. A follow-up only if the office replied or
  asked for something. **[checked: one open draft per market and action]**

## 2. Who to contact
- **The office, by role.** Address the role that acted ("the bill's lead sponsor, a council member", "the
  planning committee"). The agent does not store or show personal names. Staff often handle the issue; writing to
  the office lets the right staffer pick it up.
- **Public-record contact data only.** Official office addresses published by the government. Never personal email,
  phone, social accounts, home addresses or family members. Never scraped or purchased contact lists.
  **[checked: recipient is null until a person adds an official address]**
- **No targeting by vulnerability.** Not "swing votes", not members up for re-election, not anyone's donors.
  **[checked: forbidden-phrase list]**

## 3. What a good message looks like
Research on what legislative offices read (Congressional Management Foundation staff surveys) is consistent:
individual, specific messages are read and weighed; identical form messages mostly are not. For a local office:
- **Short:** under ~200 words, readable in a minute. **[checked: word limit]**
- **Specific:** name the action by its file number and the date it passed.
- **Local:** one concrete local fact we can stand behind (our registered hosts in the city, local spending), from our
  own data. No invented statistics, no claims about what residents think unless we measured it.
- **One ask, and a soft one:** "happy to share data", "glad to meet if useful". Never a demand, never a deadline.
  **[checked: at most one question / ask]**
- **Plain and polite:** thank them for the work regardless of whether we agree with everything else they do.

## 4. Honesty and disclosure
- **Say who we are.** Company name, the sender's real name and title, and that we operate short-term rentals in the
  city. No front groups, no writing "as a resident" for the company, no undisclosed paid voices.
  **[checked: disclosure sentence present]**
- **Truthful content.** The same truthfulness gate as the messaging funnel: nothing that misstates what the action did.
- **Assume it is public.** In most US states, email to officials about public business is a public record under
  the state's open-records law. Write every message as if it will be printed in the local paper.

## 5. Legal guardrails (confirm with counsel)
- **Lobbying registration.** Most cities, counties and states require people who lobby their officials to register
  (often within days of starting, per client, with fees and activity reports). Thresholds differ: a one-off thank-you
  may not count as lobbying, while a pattern of asks can. Before the first real send in a jurisdiction, look up its
  lobbying code and record the answer; every draft carries a registration reminder, and real sending stays off until
  counsel confirms.
- **No gifts or anything of value.** Local ethics codes limit gifts and meals to officials. The agent never offers
  tickets, stays, discounts, meals or donations, whatever the local limit. **[checked: forbidden-phrase list]**
- **No campaign topics.** No mention of elections, endorsements, contributions or votes on other matters.

## 6. Approval and sending
- **A person approves every message.** The agent drafts; a named team member edits and approves. Approval is per
  message and is recorded with who and when.
- **Nothing leaves the machine by default.** Approved messages go to a local outbox (`results/outbox/*.eml`). Real
  sending needs an official recipient address, `OUTREACH_SEND=1`, SMTP settings in `.env`, and counsel's sign-off.
- **Log everything.** Each message keeps its source, draft, edits, checks, approver and status, so the team can answer
  "who did we contact, about what, and why" at any time.

## 7. Never
Astroturf or fake grassroots; posing as residents; form-letter floods; anonymous or bot accounts; contacting family,
staff's personal accounts or homes; pressure, threats or implied consequences ("we'll remember this vote"); gifts or
offers of value; voter-file or donor targeting; "swing vote" lists; messages during active quasi-judicial matters
(e.g. a pending rezoning hearing the official will decide).

## Sources
- PIRG, *How to contact your public officials* and *5 steps to ask your local leaders to act*:
  https://pirg.org/resources/how-to-contact-your-public-officials/
- American Bar Association, *Grassroots Action Center: how to get involved*:
  https://www.americanbar.org/advocacy/governmental_legislative_work/grassroots-action-center/how-to-get-involved
- Grammarly, *How to write to your elected representative*: https://www.grammarly.com/blog/writing-tips/write-elected-representative/
- Congressional Management Foundation, *Perceptions of citizen advocacy on Capitol Hill*:
  https://openingparliament.org/storage/documents/CMF_Pubs/cwc-perceptions-of-citizen-advocacy.pdf
- Reporters Committee for Freedom of the Press, *Open Government Guide* (state-by-state public-records rules):
  https://www.rcfp.org/open-government-guide/

Not legal advice. Specifics (thresholds, what counts as lobbying) must be confirmed with counsel before any real send.
