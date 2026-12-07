# PRD — Weekly EIA Storage + Rig Count tabs

Status: DRAFT 2026-12-07 · Owner: founder · Repo: `optaimumsolutions/cot-electricity`

## 1. Goal

Add two weekly fundamentals markets to the live COT site
(https://optaimumsolutions.github.io/cot-electricity/), next to Electricity and Natural Gas:

| New top tab | Source | Released | Answers |
|---|---|---|---|
| **Storage** | EIA Weekly Natural Gas Storage Report (WNGSR) | Thursday 10:30 ET | Is the injection/withdrawal tighter or looser than normal? |
| **Rigs** | Baker Hughes North America Rotary Rig Count | Friday 1:00 pm CT | Is supply capacity growing or shrinking, and where? |

Read together with the COT natgas tab: positioning (COT) + inventory (storage) + supply (rigs), one site, one look.

**Done when:** the Thursday and Friday releases land on the site without anyone touching it, for 4 consecutive weeks.

## 2. Non-goals

- No EIA API (`api.eia.gov`) — founder rule. Use the public release files only.
- No database. Same pattern as COT: JSON files in `data/<market>/`, committed by the workflow.
- No new dependencies. Python stdlib only, as today (`.xlsx` = `zipfile` + `xml.etree`).
- No forecasts / consensus estimates (no free source; revisit later).
- No change to the existing COT tabs.

## 3. How it fits the existing repo

Today: `cot_electricity.py` fetches CFTC → writes `data/{electricity,natgas}/<date>.json` → `build_site()` injects
a JSON payload into `template.html` → `publish.yml` commits data and deploys Pages.

Plan: mirror that, one module per source, so `cot_electricity.py` stays readable.

```
storage.py        fetch + parse WNGSR      -> data/storage/<week-ending>.json
rigs.py           fetch + parse Baker Hughes -> data/rigs/<report-date>.json
cot_electricity.py  build(): add payload.storage + payload.rigs
template.html     two new top tabs (mtabs), same tokens, same SVG chart helpers
publish.yml       add release-window crons
```

Top-tab row becomes: `Electricity · Natural gas · Storage · Rigs · All contracts`.
Hash routing unchanged: `#storage/overview`, `#rigs/basins`, etc.

## 4. Ingestion — EIA Storage

**Source (verified 2026-12-07):** `https://ir.eia.gov/ngs/wngsr.json`
- Redirects to a signed `ir.eia.gov/secure/...` URL. Must follow redirects **with a cookie jar**
  (`urllib` + `http.cookiejar`), otherwise empty body. Body has a UTF-8 BOM → decode `utf-8-sig`.
- Gives, per region: current stocks, week-ago, year-ago, 5-yr avg, net change, implied flow, % vs year-ago,
  % vs 5-yr, revision/reclassification flags.
- Regions: Lower 48, East, Midwest, Mountain, Pacific, South Central (+ Salt, Nonsalt).

**Backfill:** `https://ir.eia.gov/ngs/ngshistory.xls` (same signed redirect). It is legacy `.xls` (BIFF), which
stdlib can't read. Decision needed — see §9 Q1.

**Stored record** `data/storage/2026-11-27.json`:
```json
{"week_ending":"2026-11-27","released":"2026-12-03",
 "regions":{"total":{"stocks":3834,"net_change":-24,"implied_flow":-24,
   "year_ago":3925,"five_yr":3738,"pct_yr":-2.3,"pct_5yr":2.6,"revised":false}, "east":{...}}}
```
Units: Bcf, integers. Week key = EIA "week ending" Friday.

**Idempotency:** file name = week ending. Re-fetch overwrites only if values differ (EIA revises prior week;
keep the newest and set `revised:true`).

## 5. Ingestion — Baker Hughes Rigs

**Source:** `https://rigcount.bakerhughes.com/na-rig-count` → current-week `.xlsx` links.

**M0 result (2026-12-07): automated fetch is NOT viable.** An honestly identified script got HTTP 403
"Access Denied" (Akamai) both locally and from a GitHub Actions runner (run 47849833262, branch
`spike/rigs-probe`). We do not disguise requests to get past this. Path forward = step 3 below (manual drop)
unless Baker Hughes grants access.

**Original risk note:** the site returns HTTP 403 to scripted requests (bot protection), from this machine.
M0 must test from a GitHub Actions runner before any parser is written. Fallback ladder, in order:
1. Browser-like headers from the Actions runner.
2. Direct static-file URL if the xlsx link is stable/guessable.
3. Manual drop: founder saves the xlsx into `data/rigs/inbox/` and pushes; the workflow parses it (push already
   triggers the build). Weekly 30-second task.

**Fields kept:** report date · US total · Oil / Gas / Misc · Land / Offshore · gas-relevant basins
(Haynesville, Marcellus, Utica, Permian, Eagle Ford, other) · week-over-week and year-over-year change.

**Stored record** `data/rigs/2026-12-04.json`:
```json
{"date":"2026-12-04","us":{"total":0,"oil":0,"gas":0,"misc":0,"land":0,"offshore":0},
 "basins":{"Haynesville":0,"Marcellus":0,"Permian":0}, "wow":{...}}
```

## 6. Schedule (GitHub Actions, cron is UTC)

| Release | ET time | Cron (covers EST + EDT) |
|---|---|---|
| EIA storage | Thu 10:30 | `45 14,15 * * 4` and `30 16 * * 4` |
| Baker Hughes | Fri 14:00 | `15 18,19 * * 5` and `0 20 * * 5` |
| CFTC COT (existing) | Fri 15:30 | existing `0 21 * * *`, `0 12 * * *` |

The existing twice-daily runs are the safety net for holiday shifts (EIA moves to Wed/Fri on holiday weeks;
Baker Hughes moves to Wed/Thu). Each run fetches all four sources; a source with no new week is a no-op.
A failing source must **not** block the others: log it, skip it, still deploy.

## 7. Visualization (same pattern as COT tabs)

Same `template.html` design tokens, inline-SVG chart helpers, tooltip, light/dark, mobile width.
Use `/dataviz` when building the charts. Sub-tabs per market:

**Storage**
1. *Overview* — headline cards: stocks, net change, vs 5-yr (Bcf and %), vs year-ago. Then the
   **seasonal chart**: this year's stocks line over the 5-yr min–max band + 5-yr avg line + last year.
2. *Weekly change* — bars of net injection/withdrawal vs the 5-yr average for the same week.
3. *Regions* — one small seasonal chart per region + a table (stocks, change, vs 5-yr).

**Rigs**
1. *Overview* — cards: total, gas, oil, w/w change. Line chart of gas vs oil rigs (2 years).
2. *Gas basins* — Haynesville / Marcellus / Utica lines + w/w table.
3. *All basins* — sortable table, same style as "All contracts".

Week selector: archive pages stay keyed by COT week; Storage/Rigs on that page show the latest report
dated on or before that COT date + 6 days. `index.html` always shows the newest of everything.

## 8. Milestones

| # | Deliverable | Check that proves it | Est. |
|---|---|---|---|
| M0 | Source spike | Actions run logs 200 + parsed sample for EIA json and Baker Hughes (or fallback chosen) | 1 h |
| M1 | `storage.py` + backfill | `data/storage/` has ≥ 5 years of weeks; latest matches EIA's published total | 2 h |
| M2 | `rigs.py` + backfill | `data/rigs/` latest matches Baker Hughes' published US total | 2–4 h (depends on M0) |
| M3 | Payload + tabs | `python cot_electricity.py --site _site` builds; `#storage/overview` and `#rigs/overview` render | 3 h |
| M4 | Charts via /dataviz | Seasonal band, weekly-change bars, rig lines render in light + dark at 375 px | 3 h |
| M5 | Schedule live | Thursday and Friday runs publish unattended; 4-week watch starts | 30 min |

## 8b. Status (2026-12-07)

- Storage M1, M3, M4 built on branch `feature/eia-storage`: `storage.py`, 883 weeks (2010-01-01 → 2026-11-27),
  Storage tab with Overview / Weekly change / Regions. Q1 decided: (a), one-time local xlrd convert.
- 5-yr average check: ours vs EIA within 2 Bcf on every region (same-day interpolation). Headline tiles use
  EIA's own 5-yr and year-ago figures from the release file.
- Rigs: Q2 decided, manual xlsx drop (option A).
- Not yet verified: the EIA fetch from a GitHub Actions runner (first scheduled Thursday run after merge).

## 9. Open questions (founder)

1. **Storage backfill:** `ngshistory.xls` is old Excel. Options: (a) one-time local convert to JSON with a
   dev-only lib, commit the JSON, live job uses only `wngsr.json` — *recommended*; (b) accept a dependency
   (`xlrd`) in the workflow.
2. **Rig fallback:** if M0 confirms the 403 from Actions too, is the weekly manual xlsx drop acceptable?
3. **History depth on charts:** 5 years storage (needed for 5-yr band) / 2 years rigs — OK?
4. **Alerts:** post a one-line Slack summary on each new release, or site only?
