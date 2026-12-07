#!/usr/bin/env python3
"""EIA Weekly Natural Gas Storage Report (WNGSR): fetch, store, and shape for the site.

Usage:
  storage.py                       fetch this week's report into data/storage/<week-ending>.json
  storage.py --backfill-xls FILE   one-time history load from ngshistory.xls (needs `pip install xlrd`;
                                   the scheduled job never does this, so it stays stdlib-only)

Source: https://ir.eia.gov/ngs/wngsr.json (public release file, not the EIA API). It redirects to a
signed URL that only works when cookies are kept across the redirect. Released Thursdays 10:30 ET.
"""
import argparse
import datetime as dt
import json
import sys
import urllib.request
from http.cookiejar import CookieJar
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data" / "storage"
LATEST_URL = "https://ir.eia.gov/ngs/wngsr.json"
HISTORY_URL = "https://ir.eia.gov/ngs/ngshistory.xls"
REGIONS = ["total", "east", "midwest", "mountain", "pacific", "south_central", "salt", "nonsalt"]
SERIES_WEEKS = 53  # weeks shown on the seasonal charts


def region_key(name):
    n = name.lower()
    if "lower 48" in n:
        return "total"
    if "nonsalt" in n or "non-salt" in n:
        return "nonsalt"
    if "salt" in n:
        return "salt"
    if "south central" in n:
        return "south_central"
    for r in ("east", "midwest", "mountain", "pacific"):
        if n.startswith(r):
            return r
    return None


def fetch(url):
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))
    req = urllib.request.Request(url, headers={"User-Agent": "cot-electricity (+https://github.com/optaimumsolutions/cot-electricity)"})
    with opener.open(req, timeout=60) as r:
        return r.read()


def data_file(week):
    return DATA_DIR / f"{week}.json"


def write(rec):
    f = data_file(rec["week"])
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(rec, separators=(",", ":")), encoding="utf-8")


def parse_release(raw):
    """wngsr.json -> (this week's record, {region: week-ago stocks as now published})."""
    j = json.loads(raw.decode("utf-8-sig"))
    week, week_ago = j["current_week"], j["week_ago"]
    rec = {"week": week, "released": dt.datetime.strptime(j["release_date"][:11], "%Y-%b-%d").date().isoformat(),
           "stocks": {}, "change": {}, "implied_flow": {}, "official": {}, "source": LATEST_URL}
    prior = {}
    for s in j["series"]:
        k = region_key(s["name"])
        if not k:
            continue
        vals = dict(s["data"])
        calc = s.get("calculated", {})
        rec["stocks"][k] = vals.get(week)
        rec["change"][k] = calc.get("net_change")
        rec["implied_flow"][k] = calc.get("implied_flow")
        rec["official"][k] = {"five_yr": calc.get("5yr-avg"), "pct_5yr": calc.get("pct-chg_5yr-avg"),
                              "year_ago": vals.get(j["year_ago"]), "pct_yr": calc.get("pct-change_yrago")}
        prior[k] = vals.get(week_ago)
    return rec, week_ago, prior


def update():
    """Fetch this week's release. Returns the week ending stored, or None if nothing new."""
    rec, week_ago, prior = parse_release(fetch(LATEST_URL))
    is_new = not data_file(rec["week"]).exists()
    write(rec)
    # EIA revises the prior week in each release; keep the stored copy in line.
    f = data_file(week_ago)
    if f.exists():
        old = json.loads(f.read_text(encoding="utf-8"))
        if any(prior.get(k) is not None and old["stocks"].get(k) != prior[k] for k in prior):
            old["stocks"].update({k: v for k, v in prior.items() if v is not None})
            old["revised"] = True
            write(old)
            print(f"  storage: revised week ending {week_ago}")
    print(f"  storage: week ending {rec['week']} {'(new)' if is_new else '(already held)'}, "
          f"Lower 48 {rec['stocks'].get('total')} Bcf, change {rec['change'].get('total'):+} Bcf")
    return rec["week"] if is_new else None


def backfill_xls(path):
    import xlrd  # dev-only dependency, used once to load history
    book = xlrd.open_workbook(path)
    stocks_sheet, change_sheet = book.sheet_by_name("html_report_history"), book.sheet_by_name("weekly_net_changes")
    header = stocks_sheet.row_values(6)
    cols = {region_key(h): i for i, h in enumerate(header) if isinstance(h, str) and region_key(h)}
    changes = {}
    for r in range(7, change_sheet.nrows):
        row = change_sheet.row_values(r)
        if isinstance(row[0], float):
            changes[row[0]] = {k: int(row[i]) for k, i in cols.items() if row[i] != ""}
    n = 0
    for r in range(7, stocks_sheet.nrows):
        row = stocks_sheet.row_values(r)
        if not isinstance(row[0], float):
            continue
        week = (dt.date(1899, 12, 30) + dt.timedelta(days=int(row[0]))).isoformat()
        if data_file(week).exists():
            continue  # never overwrite a release-file record with history
        write({"week": week, "stocks": {k: int(row[i]) for k, i in cols.items() if row[i] != ""},
               "change": changes.get(row[0], {}), "source": HISTORY_URL})
        n += 1
    print(f"storage: backfilled {n} weeks from {path}")


# ---------- site payload ----------

def load(until=None):
    recs = [json.loads(f.read_text(encoding="utf-8")) for f in sorted(DATA_DIR.glob("*.json"))]
    return [r for r in recs if until is None or r["week"] <= until]


def same_week(by_date, d, years_back):
    """Values on the same calendar day `years_back` years earlier, linearly interpolated between the
    two bracketing report weeks (EIA's method for its year-ago and 5-year figures)."""
    try:
        t = d.replace(year=d.year - years_back)
    except ValueError:  # Feb 29
        t = d.replace(year=d.year - years_back, day=28)
    a = next((t - dt.timedelta(days=k) for k in range(7) if t - dt.timedelta(days=k) in by_date), None)
    if a is None:
        return None
    ra, rb, f = by_date[a], by_date.get(a + dt.timedelta(days=7)), (t - a).days / 7
    if f and rb is None:
        return None

    def mix(field):
        va, vb = ra.get(field, {}), (rb or {}).get(field, {})
        return {k: va[k] + (vb[k] - va[k]) * f if f else va[k]
                for k in va if va[k] is not None and (not f or vb.get(k) is not None)}
    return {"stocks": mix("stocks"), "change": mix("change")}


def payload(until=None):
    """Latest report plus 53 weeks of seasonal context (5-yr avg/min/max, year ago) per region."""
    recs = load(until)
    if not recs:
        return None
    by_date = {dt.date.fromisoformat(r["week"]): r for r in recs}
    series = []
    for r in recs[-SERIES_WEEKS:]:
        d = dt.date.fromisoformat(r["week"])
        prior = [same_week(by_date, d, k) for k in range(1, 6)]
        ya = prior[0]
        pt = {"w": r["week"], "s": r["stocks"], "c": r.get("change", {}),
              "ya": ya["stocks"] if ya else {}, "avg5": {}, "min5": {}, "max5": {}, "cavg5": {}}
        if all(prior):
            for k in REGIONS:
                vals = [p["stocks"].get(k) for p in prior]
                if None not in vals:
                    pt["avg5"][k] = round(sum(vals) / 5)
                    pt["min5"][k], pt["max5"][k] = min(vals), max(vals)
                chg = [p.get("change", {}).get(k) for p in prior]
                if None not in chg:
                    pt["cavg5"][k] = round(sum(chg) / 5)
        series.append(pt)
    latest = recs[-1]
    return {"latest": latest, "prevWeek": recs[-2]["week"] if len(recs) > 1 else None,
            "firstWeek": recs[0]["week"], "weeks": len(recs), "series": series}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--backfill-xls", metavar="FILE", help="load history from a downloaded ngshistory.xls")
    a = ap.parse_args()
    if a.backfill_xls:
        backfill_xls(a.backfill_xls)
    else:
        update()


if __name__ == "__main__":
    sys.exit(main())
