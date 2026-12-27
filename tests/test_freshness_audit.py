import importlib.util
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    "audit_freshness", Path(__file__).resolve().parents[1] / "scripts/audit_freshness.py"
)
audit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(audit)


class FreshnessAuditTests(unittest.TestCase):
    def run_catalog(self, catalog):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "catalog.json"
            path.write_text(json.dumps(catalog), encoding="utf-8")
            with patch.object(audit, "CATALOG_PATH", path):
                return audit.run_audit(date(2026, 12, 5))

    def test_date_only_deadlines_and_inclusive_window(self):
        deadlines = [
            {"date": "2026-12-04", "at": None},
            {"date": "2026-12-05", "at": None},
            {"date": "2027-01-04", "at": None},
            {"date": "2027-01-05", "at": None},
            {"date": "2026-12-25", "at": "2026-12-25T12:00:00+08:00"},
            {"date": "2026-12-15", "at": "invalid"},
            {"date": None, "at": None},
        ]
        report = self.run_catalog({"programs": [
            {"id": "p", "universityId": "u", "deadlines": deadlines}
        ]})
        self.assertEqual(report["deadlines"]["upcomingCount"], 5)
        self.assertEqual(report["deadlines"]["passedCount"], 1)
        self.assertEqual(
            [item["date"] for item in report["deadlines"]["upcomingWithin30Days"]],
            ["2026-12-05", "2026-12-15", "2026-12-25", "2027-01-04"],
        )
        self.assertIsNone(deadlines[1]["at"])

    def test_old_source_is_not_hidden_by_recent_source(self):
        report = self.run_catalog({
            "sources": [
                {"id": "old", "checkedAt": "2026-10-01"},
                {"id": "new", "checkedAt": "2026-12-04"},
                {"id": "middle", "checkedAt": "2026-11-01"},
            ],
            "programs": [
                {"id": "mixed", "universityId": "u", "sourceIds": ["old", "new"]},
                {"id": "middle", "universityId": "u", "sourceIds": ["middle"]},
            ],
        })
        self.assertEqual(report["oldestVerifiedPrograms"][0]["id"], "mixed")
        self.assertEqual(report["oldestVerifiedPrograms"][0]["lastCheckedAt"], "2026-10-01")

    def test_hong_kong_day_title_and_linked_evidence(self):
        report = self.run_catalog({
            "sources": [{"id": "d", "checkedAt": "2026-10-04"}],
            "programs": [{
                "id": "p", "name": "计算机", "universityId": "hk", "cycle": "2027/28",
                "deadlines": [{"at": "2026-12-04T16:00:00Z", "sourceIds": ["d"]}],
                "deadlineNotice": "两份日期待确认",
            }],
        })
        row = report["deadlines"]["upcomingWithin30Days"][0]
        self.assertEqual(row["title"], "计算机")
        self.assertEqual(row["date"], "2026-12-05")
        self.assertEqual(row["notice"], "两份日期待确认")
        self.assertEqual(row["cycle"], "2027/28")
        self.assertEqual(report["oldestVerifiedPrograms"][0]["lastCheckedAt"], "2026-10-04")
        self.assertEqual(report["gaps"]["missingRequirements"][0]["title"], "计算机")
