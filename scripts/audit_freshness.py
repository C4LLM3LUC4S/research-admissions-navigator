"""Lightweight application-cycle freshness & maintenance audit for Yanxiang.

Run anytime with:
    python scripts/audit_freshness.py
    python scripts/audit_freshness.py --json
    python scripts/audit_freshness.py --as-of 2027-01-15
"""
import argparse
import json
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CATALOG_PATH = ROOT / "data" / "catalog.json"


HONG_KONG = timezone(timedelta(hours=8))


def parse_iso_date(value):
    if not value or not isinstance(value, str):
        return None
    try:
        if len(value) > 10:
            instant = datetime.fromisoformat(value)
            return instant.astimezone(HONG_KONG).date() if instant.tzinfo else None
        return date.fromisoformat(value)
    except ValueError:
        return None


def run_audit(as_of: date):
    catalog = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    sources = {s["id"]: s for s in catalog.get("sources", [])}
    programs = catalog.get("programs", [])
    faculty = catalog.get("faculty", [])
    directories = catalog.get("directories", [])

    upcoming_30d = []
    upcoming_all = 0
    passed_all = 0
    undated_programs = []
    missing_requirements = []
    missing_finances = []
    oldest_programs = []

    for p in programs:
        title = p.get("name") or p.get("title", "")
        pid = p["id"]
        uni = p["universityId"]
        if p.get("cycleVerified") is False:
            undated_programs.append({"id": pid, "universityId": uni, "title": title})
        if not p.get("requirements"):
            missing_requirements.append({"id": pid, "universityId": uni, "title": title})
        if not p.get("finances"):
            missing_finances.append({"id": pid, "universityId": uni, "title": title})

        for dl in p.get("deadlines", []):
            d = parse_iso_date(dl.get("at")) or parse_iso_date(dl.get("date"))
            if not d:
                continue
            if d >= as_of:
                upcoming_all += 1
                if d <= as_of + timedelta(days=30):
                    upcoming_30d.append({
                        "date": d.isoformat(),
                        "universityId": uni,
                        "programId": pid,
                        "title": title,
                        "cycle": dl.get("cycle") or p.get("cycle"),
                        "degree": dl.get("degree"),
                        "label": dl.get("label", ""),
                        "sourceIds": dl.get("sourceIds", []),
                        "notice": p.get("deadlineNotice"),
                    })
            else:
                passed_all += 1

        evidence_ids = set(p.get("sourceIds", []))
        for field in ("deadlines", "requirements", "finances"):
            for entry in p.get(field, []):
                evidence_ids.update(entry.get("sourceIds", []))
        for field in ("selection", "contact"):
            evidence_ids.update((p.get(field) or {}).get("sourceIds", []))
        checked_dates = [
            sources[sid]["checkedAt"]
            for sid in evidence_ids
            if sid in sources and sources[sid].get("checkedAt")
        ]
        if checked_dates:
            oldest_programs.append((min(checked_dates), uni, pid, title))

    upcoming_30d.sort(key=lambda x: (x["date"], x["universityId"], x["programId"]))
    oldest_programs.sort()

    unit_counts = Counter()
    for f in faculty:
        for uid in f.get("academicUnitIds", []):
            unit_counts[uid] += 1

    watchlist_units = []
    for row in catalog.get("academicCoverage", []):
        for u in row.get("units", []):
            if unit_counts[u["id"]] == 0 and not u["id"].endswith("-gs") and u["id"] not in ("polyu-cus", "cuhk-zhizhen"):
                watchlist_units.append({
                    "universityId": row["universityId"],
                    "unitId": u["id"],
                    "name": u["name"],
                    "url": u.get("url"),
                })

    return {
        "asOf": as_of.isoformat(),
        "catalogCheckedDate": catalog.get("checkedDate"),
        "totals": {
            "universities": len(catalog.get("universities", [])),
            "programs": len(programs),
            "faculty": len(faculty),
            "sources": len(sources),
            "directories": len(directories),
        },
        "deadlines": {
            "upcomingCount": upcoming_all,
            "passedCount": passed_all,
            "upcomingWithin30Days": upcoming_30d,
        },
        "gaps": {
            "undatedCyclePrograms": undated_programs,
            "missingRequirements": missing_requirements,
            "missingFinances": missing_finances,
            "zeroFacultyWatchlistUnits": watchlist_units,
        },
        "oldestVerifiedPrograms": [
            {"lastCheckedAt": d, "universityId": u, "id": pid, "title": t}
            for d, u, pid, t in oldest_programs[:10]
        ],
    }


def main():
    parser = argparse.ArgumentParser(description="Audit Yanxiang catalog freshness for application-cycle maintenance.")
    parser.add_argument("--as-of", default=datetime.now(HONG_KONG).date().isoformat(), help="Reference date YYYY-MM-DD (default: today)")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    args = parser.parse_args()

    report = run_audit(date.fromisoformat(args.as_of))
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return

    t = report["totals"]
    d = report["deadlines"]
    g = report["gaps"]
    print(f"Yanxiang Freshness Audit (as of {report['asOf']}, catalog checkedDate={report['catalogCheckedDate']})")
    print(f"Totals: {t['universities']} unis | {t['programs']} programs | {t['faculty']} faculty | {t['sources']} sources | {t['directories']} directories")
    print(f"Deadlines: {d['upcomingCount']} upcoming, {d['passedCount']} passed, {len(d['upcomingWithin30Days'])} within next 30 days")
    for item in d["upcomingWithin30Days"][:10]:
        print(f"  - {item['date']} [{item['universityId']}] {item['programId']} {item['title']} ({item['label']})")
        if item["notice"]:
            print("    " + item["notice"])
    print(f"Undated cycle programs (cycleVerified=False): {len(g['undatedCyclePrograms'])}")
    print(f"Missing requirements: {len(g['missingRequirements'])} | Missing finances: {len(g['missingFinances'])}")
    print(f"Watchlist 0-faculty units (establishing or WAF-gated): {len(g['zeroFacultyWatchlistUnits'])}")
    for w in g["zeroFacultyWatchlistUnits"]:
        print(f"  - [{w['universityId']}] {w['unitId']} {w['name']} ({w['url']})")
    print("Oldest 5 verified programs (re-check candidates):")
    for o in report["oldestVerifiedPrograms"][:5]:
        print(f"  - {o['lastCheckedAt']} [{o['universityId']}] {o['id']} {o['title']}")


if __name__ == "__main__":
    main()
