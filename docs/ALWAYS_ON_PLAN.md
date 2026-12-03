# Always-on infrastructure: build plan

**Author:** Opus (planning). **Builder:** Sonnet. **Written:** Dec 2, 2026, about 22:30 ET. **Demo:** Thu Dec 3, 4 pm ET.

This is the build spec for **Live mode**. In Live mode the agent sweeps real sources (council agendas and local news) for the 8 markets on a schedule. Social media is out of scope. It stores what it finds, has Claude Haiku classify it, turns that into the same risk index and alerts that Scenario mode already shows, and puts real headlines with links in the UI.

Build it in the order below. Every phase ends in something that works. If time runs out after Phase 4, you still have a working command-line sweep and real data for the demo.

---

## 0. Rules for the builder (read first)

1. **Do not break Scenario mode.** The Dec 1 → Dec 2 Austin story (`mock_feed.json`, the simulated clock, auto-investigate) is the demo's safety net. Every existing test must still pass after every phase:
   ```bash
   for t in tests/test_*.py; do .venv/bin/python $t || echo "FAIL $t"; done
   ```
2. **Live and Scenario are never mixed.** Live data never goes into `mock_feed.json`, `results/state.json` or `results/alerts.json`. Live has its own files under `data/live/` and `results/live/`.
3. **No secrets anywhere.** Never print, log or commit `.env` values. Live mode needs no new credentials. Run `.venv/bin/python scripts/secret_scan.py` at the end of every phase.
4. **No Flashpoint spend.** Live mode never calls a paid Flashpoint tool. "Investigate" in Live mode is disabled and shows "Research runs on the scenario market in this demo." The only new cost is Claude Haiku for classification, a few cents per sweep.
5. **Models:** only `config.MODEL_CHEAP` (`claude-haiku-5-5`) for classification. Never Opus or Fable.
6. **Sandbox network.** Bash commands that reach the internet need these hosts in `allowed_domains`: `news.google.com`, `webapi.legistar.com`, and `api.anthropic.com`. The Anthropic client already uses certifi (`llm._client()`), so keep it. Unit tests must **never** touch the network. They use recorded fixtures.
7. Keep prompts in `prompts/`. Keep functions small. Every new module gets a test file. Add a line to `BUILD_LOG.md` when each phase is done.

---

## 1. What was verified on Dec 2 (don't re-research)

| Source | Status from this machine | Notes |
|---|---|---|
| Google News RSS `https://news.google.com/rss/search?q=...` | **200, works.** 27 items for `"short-term rental" Austin when:30d` | Very noisy: about half the results were other cities (Westfield, East Hampton, Dallas). City filtering and classification are required. `<item>` has `title`, `link` (a Google redirect URL), `pubDate` (RFC 822), `source` (publisher name). |
| Legistar web API `https://webapi.legistar.com/v1/{client}/...` | **200, current data** for `austintexas`, `denver` and `nashville` | Austin has a City Council meeting on 2026-12-03 (EventId 4082, agenda Final, 121 items, none about rentals). STR matter search works: `$filter=substringof('short-term rental',MatterTitle)`. Recent real STR matters exist in all 3 cities (Austin's Chapter 4-23 rewrite in 2025, Denver's Nov 2026 resolution, Nashville's STR appeals board). |
| Legistar, other cities | **No client (HTTP 500)** for Bar Harbor, Asheville, New Orleans, San Diego and Portland (tried `austin`, `barharbor`, `asheville`, `nola`, `neworleans`, `sandiego`, `portland`, `portlandoregon`) | Those 5 markets are news-only in v1. Write down in `sources.json` where their agendas actually live, as a manual note. |
| GDELT | Timed out | Skip it. |
| Reddit anonymous JSON (`www.reddit.com/r/Austin/search.json`) | **403** | Needs OAuth. **Out of scope:** removed by the user on Dec 2. |
| Bluesky public search | **403** | Skip it. |
| Anthropic API | Works with `allowed_domains: ["api.anthropic.com"]` | Already fixed in `llm._client()`. |

Useful Legistar field names (verified):
- **Events:** `EventId, EventDate, EventTime, EventBodyName, EventAgendaStatusName, EventAgendaFile, EventInSiteURL, EventLocation`
- **Event items** (`/events/{id}/eventitems?AgendaNote=1&MinutesNote=0&Attachments=0`): `EventItemId, EventItemTitle, EventItemAgendaNumber, EventItemMatterId, EventItemMatterFile, EventItemMatterName, EventItemMatterType, EventItemMatterStatus, EventItemActionName, EventItemPassedFlagName, EventItemConsent`
- **Matters:** `MatterId, MatterFile, MatterTitle, MatterName, MatterTypeName, MatterStatusName, MatterIntroDate, MatterAgendaDate, MatterBodyName, MatterLastModifiedUtc`

OData notes: dates are compared as `datetime'2026-12-01'`. Combine conditions with `and` and `or`. `$top` max is 1000. Pass parameters with `httpx` `params=` and don't hand-encode them.

---

## 2. Architecture

```
            sweep.py (CLI; launchd every 4h, or the "Sweep now" button)
                 │
     ┌───────────┴──────────────┐
 legistar.py   news_rss.py                      ← steps/sources/  (live adapters: fetch raw → RawDoc)
     └───────────┬──────────────┘
                 ▼
          steps/store.py   data/live/signals.sqlite   (dedup by URL hash; sweep log)
                 ▼
          steps/classify.py  keyword prefilter → Haiku batch (prompts/classify.md) → keyword fallback
                 ▼
          steps/aggregate.py build_live_items(as_of) → FeedItem-shaped dicts (live=True)
                 ▼
          steps/risk.score_portfolio(...)  (UNCHANGED math)
                 ▼
          agent.live_portfolio_risk() → steps/alerts.evaluate(...) → results/live/alerts.json
                 ▼
          app.py  Mode toggle: [Scenario (demo story)] [Live (real sources)]
```

**Main design decision:** the live path produces **FeedItem-shaped dicts**, so `risk.score_item` can score them without changes. `score_item` reads `proposal.type`, `proposal.stage`, `proposal.vote_date` / `days_to_vote` and `signals.{news.count, social.volume_multiple}` (live items always set social to the neutral 1.0), and it calls `sources.collect(item, as_of)`. Live items get `"source_mode": "live"`, and `sources.collect` returns `[]` for them, so `score_item` falls back to `item["signals"]`, which the aggregator has already filled in. That is the only change to `steps/sources/__init__.py`. Then `score_item` must set `"simulated": not item.get("live", False)` instead of always `True`. That is the only change in `risk.py`.

---

## 3. Data contracts

Add to `contracts.py` (append only; edit nothing existing):

```python
class RawDoc(TypedDict, total=False):
    """One raw document from a live source, before classification."""
    doc_id: str          # sha1(url or source+native_id)[:16]
    market: str          # live market key, e.g. "austin" (see sources.json)
    source: str          # "legistar" | "news_rss"
    kind: Literal["agenda", "news"]
    native_id: str | None   # e.g. Legistar MatterId / EventItemId
    published: str       # ISO date YYYY-MM-DD (UTC)
    title: str
    url: str
    text: str            # snippet/body, <= 2000 chars
    publisher: str | None
    meta: dict           # adapter-specific: {"event_date", "body", "matter_status", "agenda_number", "score", "num_comments"}

class Classification(TypedDict, total=False):
    relevant: bool               # about STR regulation in THIS market
    market_match: bool           # the doc is about this market's jurisdiction (not another city)
    policy_type: Literal["ban", "cap", "moratorium", "licensing", "study", "tax", "enforcement", "other", "none"]
    stage: Literal["floated", "drafted", "hearing_scheduled", "on_agenda", "passed", "failed", "none"]
    vote_date: str | None        # YYYY-MM-DD if the doc states one
    stance: Literal["restrictive", "permissive", "neutral"]   # direction of the proposal vs STR hosts
    summary: str                 # <= 25 words, factual
    confidence: float            # 0-1
    method: Literal["llm", "keyword"]
```

Add `"tax": 0.4, "enforcement": 0.35, "other": 0.3, "none": 0.05` to `config.SEVERITY`, and `"passed": 0.3, "failed": 0.05, "none": 0.0` to `config.STAGE`, **only if those keys are missing**. Run `test_risk.py` afterwards: Scenario scores must not change.

---

## 4. Source registry: `sources.json`

Keep the existing `default`, `planned_adapters` and `markets` keys so Scenario mode doesn't change. Add a new top-level `"live"` block, and rename `planned_adapters` to describe what is now implemented.

```json
"live": {
  "sweep_every_hours": 4,
  "lookback_days": 30,
  "keywords": ["short-term rental", "short term rental", "STR", "vacation rental", "Airbnb", "VRBO",
               "home-sharing", "homestay", "transient rental", "night cap", "rental registration"],
  "markets": {
    "austin":      {"city": "Austin, TX",      "legistar": "austintexas", "news_terms": ["Austin"],          "exclude_terms": ["Austin Peay"]},
    "denver":      {"city": "Denver, CO",      "legistar": "denver",      "news_terms": ["Denver"]},
    "nashville":   {"city": "Nashville, TN",   "legistar": "nashville",   "news_terms": ["Nashville", "Metro Council"]},
    "bar-harbor":  {"city": "Bar Harbor, ME",  "legistar": null, "news_terms": ["Bar Harbor"],   "agenda_note": "Town council agendas: town website (no API)."},
    "asheville":   {"city": "Asheville, NC",   "legistar": null, "news_terms": ["Asheville", "Buncombe"], "agenda_note": "City council agendas: city website (no Legistar client)."},
    "new-orleans": {"city": "New Orleans, LA", "legistar": null, "news_terms": ["New Orleans", "NOLA"], "agenda_note": "City council: council.nola.gov (no Legistar client found)."},
    "san-diego":   {"city": "San Diego, CA",   "legistar": null, "news_terms": ["San Diego"],    "agenda_note": "No Legistar client found."},
    "portland":    {"city": "Portland, OR",    "legistar": null, "news_terms": ["Portland Oregon", "Portland city council"], "agenda_note": "No Legistar client found."}
  }
}
```

`city` must match the keys in `company_profile.json` and `mock_markets.json` `coords`, so revenue exposure and map pins work with no extra mapping. Add `steps/sources/__init__.py: live_registry() -> dict` that returns `registry()["live"]`.

---

## 5. Adapters (`steps/sources/`)

All adapters share this interface, which is separate from the Scenario `Source.fetch`:

```python
def fetch_live(market_key: str, cfg: dict, since: str, client: httpx.Client) -> list[RawDoc]
```
- `since` is an ISO date. Return docs published on or after it.
- **Never raise** for network or parse errors. Catch them, then `return []` and log through `steps.store.log_error(...)`. One dead source must never stop a sweep.
- Use the `httpx.Client` passed in. `sweep.py` creates it with `timeout=20`, `follow_redirects=True`, `verify=certifi.where()` and header `User-Agent: policy-pulse-research/0.1 (hackathon prototype)`.
- Keep each adapter's parsing in a pure function (`parse_*`) that takes the raw response body, so tests can feed it recorded fixtures.

### 5a. `news_rss.py` (build first: it covers all 8 markets)
- One query per market: `"short-term rental" OR "vacation rental" OR Airbnb` plus `AND ("<term1>" OR "<term2>")` plus `when:{lookback_days}d`. Pass the whole thing as `q` to `https://news.google.com/rss/search` with `hl=en-US&gl=US&ceid=US:en`.
- `parse_rss(xml_text, market_key) -> list[RawDoc]`: use `xml.etree.ElementTree`. For each `<item>`, take `title` (strip the trailing `" - Publisher"`), `link`, `pubDate` (`email.utils.parsedate_to_datetime` → UTC date), `source` text as `publisher`, and `description` (strip HTML tags with a regex) as `text`. Use `doc_id = sha1(link)`. Set `kind = "news"`.
- **Pre-filter in code**, before classification: drop items whose title and description don't mention any `news_terms` (case-insensitive) or do mention an `exclude_terms`. The Dec 2 test showed most of the noise is other cities.
- Don't follow the Google redirect links (slow, and not needed). Store the Google link as `url`. The UI shows the publisher name next to it.

### 5b. `legistar.py` (Austin, Denver, Nashville)
Make two calls per market, both with `$top=50`:
1. **Matters:** `/v1/{client}/matters` with `$filter=(substringof('short-term rental',MatterTitle) or substringof('short term rental',MatterTitle) or substringof('vacation rental',MatterTitle)) and MatterLastModifiedUtc ge datetime'{since}'` and `$orderby=MatterLastModifiedUtc desc`. This gives one `RawDoc` per matter: `kind="agenda"`, `native_id=MatterId`, `published=MatterIntroDate or MatterLastModifiedUtc` (date only), title `MatterTitle`, url `https://{client}.legistar.com/LegislationDetail.aspx?ID={MatterId}&GUID={MatterGuid}`, and meta `{matter_status, matter_type, body: MatterBodyName, agenda_date: MatterAgendaDate}`.
   - If the API rejects the combined `or`/`and` filter, fall back to one call per phrase and merge by `MatterId`.
2. **Upcoming agendas:** `/v1/{client}/events` with `$filter=EventDate ge datetime'{today}' and EventDate le datetime'{today+21d}'`. For each event, `GET /events/{EventId}/eventitems?AgendaNote=1&MinutesNote=0&Attachments=0` and keep items whose `EventItemTitle` or `EventItemMatterName` matches any keyword (case-insensitive). Each match becomes a `RawDoc` with `kind="agenda"`, `native_id=EventItemId`, `published=today`, url `EventInSiteURL`, and meta `{event_date: EventDate[:10], body: EventBodyName, agenda_number, matter_id, matter_status}`.
   - Cap it at 15 events per market. This is the slow part: Austin's Dec 3 agenda alone has 121 items.
- **Stage from agenda structure (code, not LLM).** A matching agenda item on a future event sets stage `on_agenda` and `vote_date = event_date`, but only when `EventBodyName` contains "Council" (committees count as `hearing_scheduled`). A matter with status like "Adopted" or "Passed" counts as `passed`. Store these as `meta.stage_hint` and `meta.vote_date_hint`. The aggregator trusts these over the LLM.

---

## 6. Store: `steps/store.py` (stdlib `sqlite3`, file `data/live/signals.sqlite`)

Add `data/` to `.gitignore`. Recorded test fixtures live in `tests/fixtures/live/` and **are** committed.

```sql
CREATE TABLE IF NOT EXISTS docs (
  doc_id TEXT PRIMARY KEY, market TEXT NOT NULL, source TEXT NOT NULL, kind TEXT NOT NULL,
  native_id TEXT, published TEXT NOT NULL, first_seen TEXT NOT NULL,   -- first_seen = sweep timestamp UTC ISO
  title TEXT, url TEXT, text TEXT, publisher TEXT, meta TEXT,            -- meta = JSON
  prefilter_pass INTEGER NOT NULL DEFAULT 1,
  classification TEXT, classified_at TEXT                              -- JSON Classification or NULL
);
CREATE INDEX IF NOT EXISTS docs_market_pub ON docs(market, published);
CREATE TABLE IF NOT EXISTS sweeps (
  sweep_id TEXT PRIMARY KEY, started TEXT, finished TEXT, markets TEXT,
  new_docs INTEGER, classified INTEGER, errors TEXT, llm_cost_usd REAL     -- errors = JSON list of {market, source, msg}
);
```

Functions:
- `connect(path=None) -> sqlite3.Connection` (path is overridable for tests)
- `upsert_docs(conn, docs: list[RawDoc], sweep_ts) -> int` (number new): `INSERT OR IGNORE`. Never overwrite `first_seen`. If a Legistar doc reappears with a changed `meta.matter_status`, update `meta` and set `classification=NULL`, so it gets reclassified.
- `unclassified(conn, limit=200) -> list[dict]` returns `prefilter_pass=1 AND classification IS NULL`.
- `set_classification(conn, doc_id, cls)`
- `docs_for(conn, market, since) -> list[dict]`
- `start_sweep / finish_sweep / last_sweep(conn) -> dict | None`
- `log_error(...)`: append to an in-memory list that `sweep.py` writes into `sweeps.errors`.

---

## 7. Classifier: `steps/classify.py` + `prompts/classify.md`

- `classify_pending(conn, use_llm: bool, emit) -> dict` returns `{"llm": n, "keyword": m, "cost_usd": x}`.
- `use_llm` comes from a new flag `config.classify_llm()`: env `CLASSIFY_LLM`, default `"1"` when `LLM_MOCK=0`, else `"0"`. It's a separate flag so that `LLM_MOCK=1` (canned research) can still use real Haiku for the sweep: `CLASSIFY_LLM=1`.
- **Batching:** 20 docs per Haiku call. Send `[{i, market_city, kind, title, text[:600], meta_hints}]`. The response must be `{"results": [{i, ...Classification fields}]}`. Use `llm.call_json("classify", system, user, model=config.MODEL_CHEAP, max_tokens=4000)`, which already caches by content.
  - `llm.call_json` returns fixtures when `config.llm_mock()`, so call a small new helper `llm.call_json_real(...)` that skips the mock check. Factor it out of `call_json` and leave `call_json`'s behaviour exactly the same.
- **Fallback** `keyword_classify(doc) -> Classification`: `relevant` if a keyword plus a market term are present. Set `policy_type` from regexes (`ban|prohibit` → ban, `cap|limit .* nights|90[- ]night` → cap, `moratorium` → moratorium, `licen[cs]e|permit|registration` → licensing, `study|task force|report` → study, `tax|HOT|occupancy tax` → tax, otherwise other). Take `stage` from `meta.stage_hint`, else `floated` for news. `stance`: "restrictive" if ban/cap/moratorium/enforcement, else "neutral". `confidence` is 0.4 and `method` is "keyword". If the LLM call fails or doesn't parse, use the fallback and keep going.
- **Cost:** log usage like the other calls. Estimate about 8 batches × 8 markets per first sweep, then a handful per sweep after that. Show `llm_cost_usd` per sweep.

`prompts/classify.md` content, in substance:
> You label documents for a short-term-rental (STR) company's policy team. For each document, decide if it is about **government regulation of short-term rentals in the named market** (city/county/state actions that apply there). Market news about tourism, a single property, or STR regulation in a *different* city is `relevant: false` (`market_match: false` for other cities). Use only what the text says; if a vote date is not explicitly stated, return null. `stage`: floated = discussed/proposed publicly; drafted = ordinance text exists; hearing_scheduled = committee hearing set; on_agenda = scheduled for a council vote; passed/failed = decided. `stance` describes the proposal's effect on hosts, not the article's tone. Summary: one factual sentence, no adjectives, ≤25 words. Return JSON only.

---

## 8. Aggregator: `steps/aggregate.py`

`build_live_items(conn, as_of: str, live_cfg: dict, profile: dict) -> list[dict]`. It returns **one FeedItem-shaped dict per market**, all 8 every time, so the map is always full.

For each market:
1. `docs = docs_for(conn, market, since=as_of - lookback_days)`. `rel` is the docs where `classification.relevant and market_match`.
2. **Lead proposal:** among `rel`, choose the doc with the highest `SEVERITY[type] × STAGE[stage]`, preferring Legistar docs (structural hints) and breaking ties by newest. If `rel` is empty: `proposal = {"title": "No active STR proposal found", "type": "none", "stage": "none", "vote_date": None}`.
3. **Stage and vote date:** use `meta.stage_hint` and `meta.vote_date_hint` from Legistar first, then the LLM's `stage`/`vote_date` taken from 2 or more independent docs (or 1 doc with confidence ≥ 0.7), else `floated`. Drop vote dates before `as_of`.
4. **Momentum** (math kept compatible with `risk.momentum_factor`):
   - `news.count` = relevant news docs with `published` in the last 7 days.
   - `baseline_week` = relevant news over days 8–35 ÷ 4 (floor 0.5).
   - Store `news.count` raw, because `momentum_factor` scales by `/15`. Also store `news.trend = count / baseline_week` for display.
   - `social.volume_multiple` is always `1.0` (neutral) with `"summary": "Social media not monitored"`. Momentum therefore comes from news only. Note this in the UI.
   - **Cold-start caveat:** the first sweep only sees about 30 days of RSS, so the baseline is thin. Show "baseline building (N days of history)" until 14 days of sweeps exist. RSS pubDates already go back about 30 days, so it isn't zero on day 1.
5. Build the item:
   ```python
   {"id": f"live-{market}", "city": cfg["city"], "live": True, "source_mode": "live",
    "proposal": {"title": lead.summary or lead.title, "type": ..., "stage": ..., "vote_date": ...,
                 "process": {"body": lead.meta.body or f"{city} city council", "disclosure": "Confirm lobbying registration rules with counsel."}},
    "signals": {"agenda": {...summary of lead agenda doc or "No matching agenda items"},
                "news": {"count": n7, "summary": f"{n7} relevant local stories in 7 days ({trend:.1f}x usual)", "trend": trend},
                "social": {"volume_multiple": 1.0, "summary": "Social media not monitored"}},
    "evidence": [ {title, url, publisher, published, source, kind, summary} ... top 5 relevant, newest first ],
    "coverage": {"legistar": bool, "news_rss": True, "agenda_note": cfg.get("agenda_note")},
    "watchlist_only": True}   # Live markets are never auto-investigated
   ```
6. `days_to_vote` is computed by `risk._days` from `vote_date`, so nothing more is needed.

---

## 9. Sweep runner: `sweep.py` (project root)

```
.venv/bin/python sweep.py --once [--markets austin,denver] [--no-llm] [--since 2026-11-01]
.venv/bin/python sweep.py --loop --every 4h           # foreground loop for a terminal tab
.venv/bin/python sweep.py --status                     # last sweep, doc counts per market, errors
.venv/bin/python sweep.py --snapshot                   # freeze current live state for offline demo
```

`run_sweep(markets=None, use_llm=None, emit=print) -> dict`:
1. `start_sweep`.
2. For each market and each adapter in its config, call `fetch_live` and then `upsert_docs`, emitting `"Austin: news 12 (3 new), legistar 2 (1 new)"`.
3. Run the prefilter, then `classify_pending`.
4. `as_of = today (America/New_York)`. Then `build_live_items`.
5. Call `agent.live_portfolio_risk(items, as_of)` (§10), which scores them, records history and raises alerts.
6. `finish_sweep` and write `results/live/latest.json` = `{sweep, items, risk, alerts_new}`. The UI reads this file, so it never needs network access to render.

- `--snapshot` copies `results/live/latest.json` and `data/live/signals.sqlite` to `results/live/snapshot-<ts>/`. Add `LIVE_SNAPSHOT=<path>` env support in the UI loader, so the demo can run on frozen real data if the venue Wi-Fi fails.
- **Scheduler:** add `scripts/install_launchd.sh`, which writes `~/Library/LaunchAgents/com.policypulse.sweep.plist` (`StartInterval` 14400, `ProgramArguments` = venv python plus `sweep.py --once`, `WorkingDirectory` = project, stdout/stderr to `data/live/sweep.log`). The sandbox blocks `launchctl` and writes outside the project, so **the user runs** `bash scripts/install_launchd.sh` and `launchctl load ...` in their own terminal. The script just prints the commands. The simpler alternative for the hackathon is `sweep.py --loop --every 4h` in a Terminal panel tab.
- Sweeps from the scheduler run outside the sandbox, so no `allowed_domains` are needed there.
- **Lock:** use `data/live/sweep.lock` (pid + timestamp, considered stale after 30 min) so the button and the loop never run at the same time.

---

## 10. Agent and alert integration (`agent.py`, `steps/learn.py`)

- `learn.py`: add `LIVE = RESULTS / "live"` plus `load_live_state() / save_live_state()` (`results/live/state.json`: `{risk_history}`) and `load_live_alerts() / save_live_alerts()` (`results/live/alerts.json`). These are new functions. Don't change the existing ones. Keep path resolution at call time, like `_alerts_file()`, so `tests/v2_helpers.temp_results` still works. Point `LIVE` at `RESULTS` when called.
- `agent.py`, all new functions:
  - `live_portfolio_risk(items, as_of) -> list[RiskScore]`: `risk.score_portfolio(items, as_of, prev_scores=<live risk_history for previous sweep>, include_watchlist=True)`. Save the history keyed by sweep date. Call `alerts.evaluate(risk, items, triage=None, sim_date=as_of, existing=load_live_alerts(), mock=False, researched=set())`.
    - Check that `evaluate` handles `triage=None`. If not, pass `{"allocations": []}`.
    - Live alerts are informational: map `approval_needed` to status `"info"` and the label "Live signal. Research runs on the scenario market in this demo."
  - `live_state() -> dict` reads `results/live/latest.json` (or `LIVE_SNAPSHOT`) for the UI.
  - `run_live_sweep(emit)` is a thin wrapper around `sweep.run_sweep` for the button.
- Every live alert bullet must cite an evidence headline (title plus publisher) so nothing in Live mode is invented. Alert text is code-built, as it is today.

---

## 11. UI (`app.py`, `ui_v2.py`)

- **Mode toggle** at the top of `risk_overview` with `st.segmented_control` (or radio): `Scenario (demo story)` | `Live (real sources)`. Store it in `st.session_state["mode"]`. The default is Scenario.
- **In Live mode:**
  - **Banner:** "Live mode: real public sources, swept {last_sweep_relative} ({n_docs} documents, {n_relevant} relevant). Risk scores use the same formula as the scenario; they are a triage index, not a probability."
  - **Map and ranked list:** reuse `ui_v2.pydeck_map`, `factor_chart` and `ranked_list` on `live_state()["risk"]`. The tier colours are the same.
  - **Market detail** (expander per market): lead proposal, stage, vote date, coverage chips (`Agenda API ✓` / `Agenda: manual (no API)` / `News ✓` / `Social: not monitored`), and **evidence list** with real links (`[title](url) · publisher · date · Legistar/News`).
  - **Alert feed:** `load_live_alerts()`, with no Investigate button. It shows "Open market".
  - **Sidebar:** a "Sweep now" button that calls `agent.run_live_sweep` with a live `st.status` progress feed, plus last sweep time, per-source error count, Haiku cost of the last sweep, and a "Use snapshot" toggle.
  - **No simulated-date chip and no Advance button** (they only belong to Scenario).
- **Scenario mode is unchanged.** Add one line under its banner: "Fictional scenario on a simulated clock. Switch to Live to see today's real sources."
- If `results/live/latest.json` doesn't exist, Live mode shows "No sweep yet. Run `python sweep.py --once` or click Sweep now", not an error.

---

## 12. Tests (offline, recorded fixtures)

`scripts/record_live_fixtures.py` (run once with network): saves raw responses to `tests/fixtures/live/`:
- `gnews_austin.xml`, `gnews_barharbor.xml`
- `legistar_austintexas_matters.json`, `legistar_austintexas_events.json`, `legistar_austintexas_eventitems_<id>.json`

Before saving, **scrub** anything that looks like a token. Responses contain no secrets, but check anyway with `secret_scan.py`.

New test files (same style as the existing ones: plain asserts and a `__main__` runner):
- `tests/test_live_sources.py`
  - `parse_rss` gives the right count and dates.
  - The prefilter drops other-city items (the Westfield/East Hampton example).
  - Legistar matter → RawDoc url format.
  - An agenda item on a future Council event becomes `stage_hint=on_agenda` with `vote_date_hint` set.
  - A committee event becomes `hearing_scheduled`.
  - An adapter given an `httpx.MockTransport` that raises returns `[]`.
- `tests/test_store.py` (tmp sqlite): upsert dedups, `first_seen` is stable, a status change resets classification, and `last_sweep` works.
- `tests/test_classify.py`: keyword fallback types. With a monkeypatched `llm.call_json_real` returning a canned batch, results map back by `i`. On an LLM exception it falls back to keyword. Haiku is the model used.
- `tests/test_aggregate.py`: an empty market gives the `none`/`none` item and a low score. A Legistar on_agenda doc wins the lead. Momentum: 6 docs this week against a baseline of 1.5/week gives trend 4.0. Vote dates in the past are dropped. All 8 markets are always returned.
- `tests/test_live_integration.py`: build a store from the fixtures, run `run_sweep` with adapters monkeypatched to fixture readers and `use_llm=False`, then assert that `results/live/latest.json` exists, contains 8 risk rows, and every evidence URL starts with `http`. **Assert that `results/state.json` and `results/alerts.json` are untouched** (Scenario isolation).
- `tests/test_ui_v2.py`: add a case where AppTest switches to Live with a fixture `latest.json`. Check that the banner text is there, no exception occurs, and there's no `advance_main_btn` in Live.

---

## 13. Build order, time boxes and acceptance checks

| Phase | Work | Time | Done when |
|---|---|---|---|
| 1 | Contracts, config keys, `sources.json` live block, `store.py`, `test_store.py` | 45m | store tests pass; all old tests pass |
| 2 | `news_rss.py` + prefilter, `record_live_fixtures.py` (news part), `test_live_sources.py` (news) | 1h | `sweep.py --once --no-llm --markets austin` (real network) stores ≥5 Austin docs; prefilter drops other cities |
| 3 | `legistar.py` (matters + upcoming agendas), fixtures, tests | 1.5h | real sweep stores Austin/Denver/Nashville STR matters; Austin's Dec 3 council agenda gives 0 false positives |
| 4 | `classify.py` + prompt + keyword fallback, `aggregate.py`, `sweep.py --once/--status`, `agent.live_portfolio_risk`, learn live paths, tests | 2h | **first real sweep with `CLASSIFY_LLM=1`** gives `results/live/latest.json` with 8 scored markets; you hand-check 20 classifications and record accuracy in BUILD_LOG |
| 5 | UI Live mode (toggle, banner, map, evidence, Sweep now, snapshot) + AppTest | 1.5h | browser check on port 8502: toggle both ways, Scenario story still works end to end |
| 6 | `--loop`, lock, `--snapshot`, `install_launchd.sh`, README "Live mode" section, `.env.example` | 45m | loop runs 2 sweeps (use `--every 5m` to test) without duplicate docs; snapshot loads in UI |

**Cut lines if time runs short:** skip the launchd script (use `--loop` in a terminal tab). Then skip the Legistar event-items crawl (matters only). Don't skip the Scenario isolation test or the snapshot.

---

## 14. Tonight and tomorrow (operator checklist)

1. **Tonight, after Phase 4:**
   ```bash
   CLASSIFY_LLM=1 .venv/bin/python sweep.py --once
   ```
   Run it with `allowed_domains` `news.google.com`, `webapi.legistar.com`, `api.anthropic.com`. Check `--status`. Read the Austin evidence list by hand and fix prompt or prefilter errors. Expect Austin to come out **Low/Watch** in reality: there is no live 90-night cap. That's fine, and honest.
2. Start the loop in a Terminal panel tab:
   ```bash
   .venv/bin/python sweep.py --loop --every 4h
   ```
   The terminal tab runs outside the sandbox, so it has network.
3. **Tomorrow morning:** confirm there are 2 or more sweeps, then take a snapshot:
   ```bash
   .venv/bin/python sweep.py --snapshot
   ```
   Note the path for `LIVE_SNAPSHOT`.
4. **Demo framing (about 30 seconds of the 3–4 minutes):** "Everything you just saw is a scenario on a simulated clock. Here's the same agent on today's real sources." Toggle to Live, show the map, open Austin's real evidence (the real Chapter 4-23 history and current news), click Sweep now, or show the last sweep time if the network is flaky.
5. Update `README.md` under "What is real and what is simulated": live adapters are now implemented (Legistar for 3 cities, Google News RSS for all 8; social media not monitored); classification by Claude Haiku; scenario data is still fictional.

---

## 15. Honesty and safety rules for Live mode
- Show real headlines only as title, publisher, date and link. Never copy article bodies into the UI. Snippets are for classification only.
- Officials appear only as they do in public agenda records (body names). `entrypoints.check()` rules still apply if entry points are ever shown for live markets (not in v1).
- Label every live risk score "computed from public sources at <time>". Label every classification "AI-classified (Haiku)" or "keyword-classified".
- Rate limits: at most one sweep per 30 minutes from the button (lock plus timestamp check). Use polite `$top` values and keep Legistar to 15 events per market.
