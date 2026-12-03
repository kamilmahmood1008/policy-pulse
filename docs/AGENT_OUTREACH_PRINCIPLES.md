# Agent outreach principles

How Policy Pulse reaches out to public officials, and what it will never do. Written 2026-12-03 from the research
listed at the end. The code enforces the rules marked **[checked]** (`steps/outreach.py::check`); the rest are
instructions in `prompts/outreach.md` and the approval step.

Each section ends with the **evidence** behind it. *(verified)* means we read the claim in the cited source;
*(to confirm)* means it came from a summary or secondary source and must be checked before anyone relies on it.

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

**Evidence.**
- Harassment of local officials is common and reaches their families. In a 2024 National League of Cities survey of
  256 mayors, council members and city managers, 73% had been harassed personally, 23% said family or loved ones had
  been, and almost 60% said it had worsened since they took office. *(verified: NLC 2024)* An earlier NLC survey put
  harassment, threats or violence at 81%. *(to confirm: NLC 2021; different question wording)* A company writing to
  officials' homes, families or personal accounts adds to that pressure, so we use official office channels only.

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

**Evidence.**
- **Individual beats form.** In CMF's *Perceptions of Citizen Advocacy on Capitol Hill* (2011), 88% of staff said
  an individualized email has some or a lot of influence, against 51% for a form email. *(to confirm against the
  original report)* CMF's later work says what staff weigh is how personal the message is, not whether it comes by
  email or post. *(to confirm)*
- **AI drafts need real local detail.** Kreps & Kriner sent over 32,000 emails to about 7,000 US state legislators.
  AI-written emails got a 15.4% response rate against 17.3% for human-written ones: a small but statistically
  significant gap. Legislators said they spot fakes by a "lack of geographical markers". *(verified: Cornell
  Chronicle on Kreps & Kriner, New Media & Society, 2023)* This is why every draft must carry one real local fact
  from our own data and name the specific action.

## 4. Honesty and disclosure
- **Say who we are.** Company name, the sender's real name and title, and that we operate short-term rentals in the
  city. No front groups, no writing "as a resident" for the company, no undisclosed paid voices.
  **[checked: disclosure sentence present]**
- **Truthful content.** The same truthfulness gate as the messaging funnel: nothing that misstates what the action did.
- **Assume it is public.** In most US states, email to officials about public business is a public record under
  the state's open-records law. Write every message as if it will be printed in the local paper.

**Evidence.**
- **Fake voices get caught, and cost money.** The New York Attorney General found that nearly 18 million of the more
  than 22 million comments sent to the FCC in 2017 were fake. About 8.5 million impersonated real people, and another
  9.3 million used made-up identities, mostly generated by one person with automated software. Three lead-generation
  firms paid over $4.4 million in penalties and disgorgement. *(verified: NY AG, 2021)* A later round of settlements
  totalled $615,000. *(to confirm: NY AG, 2023)* Agent-generated volume is exactly the risk here, which is why we
  write as the company, never as residents, one message per action.

## 5. Legal guardrails (confirm with counsel)
- **Lobbying registration.** Most cities, counties and states require people who lobby their officials to register
  (often within days of starting, per client, with fees and activity reports). Thresholds differ: a one-off thank-you
  may not count as lobbying, while a pattern of asks can. Before the first real send in a jurisdiction, look up its
  lobbying code and record the answer; every draft carries a registration reminder, and real sending stays off until
  counsel confirms.
- **No gifts or anything of value.** Local ethics codes limit gifts and meals to officials. The agent never offers
  tickets, stays, discounts, meals or donations, whatever the local limit. **[checked: forbidden-phrase list]**
- **No campaign topics.** No mention of elections, endorsements, contributions or votes on other matters.

**Evidence.**
- **Registration thresholds are low.** *(both to confirm with the city before any send)*

  | City | Who must register | Deadline |
  |---|---|---|
  | Austin, TX (City Code ch. 4-8, since 2017) | $2,000 in lobbying compensation, **or** 26+ hours of compensated lobbying per quarter | check Code §4-8; annual fee (individual $300) per City Auditor |
  | New York City (Admin. Code lobbying law) | over $5,000 a year in combined compensation and expenses (raised from $2,000 in 2014) | 15 days, with the City Clerk |

  An in-house policy lead whose job includes contacting officials can cross these quickly. That is why the doc treats
  a *pattern* of outreach as potential lobbying, not just a single paid campaign.
- **Quasi-judicial matters are different.** In *Fasano v. Board of County Commissioners* (Or. 1973) the Oregon
  Supreme Court treated a site-specific rezoning as quasi-judicial rather than legislative. Florida courts later
  relied on it (*Jennings v. Dade County*) when treating ex parte contact with quasi-judicial decision-makers as
  improper. *(to confirm: case summaries and Florida AG material)* Hence the never-list rule on pending hearings.

## 6. Approval and sending
- **A person approves every message.** The agent drafts; a named team member edits and approves. Approval is per
  message and is recorded with who and when.
- **Nothing leaves the machine by default.** Approved messages go to a local outbox (`results/outbox/*.eml`). Real
  sending needs an official recipient address, `OUTREACH_SEND=1`, SMTP settings in `.env`, and counsel's sign-off.
- **Log everything.** Each message keeps its source, draft, edits, checks, approver and status, so the team can answer
  "who did we contact, about what, and why" at any time.

**Evidence.**
- **Human oversight as a design pattern.** EU AI Act Article 14 says high-risk AI systems must let people oversee
  them while in use: understand the system's limits, watch for automation bias, interpret outputs, override or
  reverse an output, and stop the system. *(verified: AI Act Art. 14)* Our outreach tool is probably not "high-risk"
  under the Act, so we claim alignment with the principle, not compliance: the agent drafts, a named person can edit,
  reject or approve each message, and sending is off by default.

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
- Cornell Chronicle, *Lawmakers struggle to differentiate AI and human emails* (Kreps & Kriner, *New Media &
  Society*, 2023): https://news.cornell.edu/node/326148
- New York Attorney General, report on millions of fake FCC comments (2021):
  https://ag.ny.gov/press-release/2021/attorney-general-james-issues-report-detailing-millions-fake-comments-revealing
- National League of Cities, *73% of local officials report experiencing harassment* (2024):
  https://www.nlc.org/post/2024/09/18/73-of-local-officials-report-experiencing-harassment-according-to-new-national-league-of-cities-survey/
- National League of Cities, harassment, threats and violence report (2021):
  https://www.nlc.org/post/2021/11/10/new-report-harassment-threats-and-violence-directed-at-local-elected-officials-rising-at-an-alarming-rate/
- EU AI Act, Article 14 (human oversight): https://artificialintelligenceact.eu/article/14/
- Bolder Advocacy, *Austin lobbying factsheet*: https://www.bolderadvocacy.org/wp-content/uploads/2018/08/Austin-factsheet.pdf
- Greenberg Traurig, *New rules regarding New York City lobbying* (2015):
  https://www.gtlaw.com/ar/insights/2015/11/important-new-rules-regarding-new-york-city-lobbying-take-effect
- *Fasano v. Board of County Commissioners of Washington County*, 264 Or. 574, 507 P.2d 23 (1973).

Not legal advice. Specifics (thresholds, what counts as lobbying) must be confirmed with counsel before any real send.
