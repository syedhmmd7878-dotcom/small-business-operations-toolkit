import csv
import json
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

import operations_toolkit as toolkit

ROOT = Path(__file__).resolve().parent


def rows(headers, *values):
    return [(idx + 2, dict(zip(headers, value))) for idx, value in enumerate(values)]


class AttendanceTests(unittest.TestCase):
    def test_monthly_totals(self):
        result = toolkit.attendance_report(rows(toolkit.ATTENDANCE_FIELDS,
            ("2026-01-02", "Staff A", "present", "office", "09:10", "18:00", "60"),
            ("2026-01-03", "Staff A", "half_day", "field", "09:00", "13:00", "0"),
            ("2026-01-04", "Staff A", "absent", "", "", "", ""),
            ("2026-01-05", "Staff A", "leave", "", "", "", ""),
        ), late_after=540, early_before=1080)[0]
        self.assertEqual((result["present"], result["half_day"], result["absent"], result["leave"]), (1, 1, 1, 1))
        self.assertEqual((result["office_days"], result["field_days"]), (1, 1))
        self.assertEqual((result["late_arrivals"], result["early_departures"]), (1, 1))
        self.assertEqual(result["net_work_minutes"], 710)

    def test_missing_timing_and_unconfigured_policy(self):
        report = toolkit.attendance_report(rows(toolkit.ATTENDANCE_FIELDS,
            ("2026-01-02", "Staff A", "present", "field", "09:00", "", ""),
        ))[0]
        self.assertEqual(report["incomplete_timing_days"], 1)
        self.assertEqual(report["days_with_net_time"], 0)
        self.assertEqual(report["late_arrivals"], "")
        self.assertEqual(report["early_departures"], "")

    def test_duplicate_record(self):
        record = ("2026-01-02", "Staff A", "absent", "", "", "", "")
        with self.assertRaisesRegex(toolkit.InputError, "duplicate attendance"):
            toolkit.attendance_report(rows(toolkit.ATTENDANCE_FIELDS, record, record))

    def test_absent_requires_blank_work(self):
        with self.assertRaisesRegex(toolkit.InputError, "absent/leave"):
            toolkit.attendance_report(rows(toolkit.ATTENDANCE_FIELDS,
                ("2026-01-02", "Staff A", "absent", "office", "", "", "")))

    def test_rejects_impossible_timing(self):
        with self.assertRaisesRegex(toolkit.InputError, "before in_time"):
            toolkit.attendance_report(rows(toolkit.ATTENDANCE_FIELDS,
                ("2026-01-02", "Staff A", "present", "office", "18:00", "09:00", "0")))

    def test_rejects_break_longer_than_work(self):
        with self.assertRaisesRegex(toolkit.InputError, "exceeds elapsed"):
            toolkit.attendance_report(rows(toolkit.ATTENDANCE_FIELDS,
                ("2026-01-02", "Staff A", "present", "office", "09:00", "10:00", "90")))


class SalesTests(unittest.TestCase):
    def test_history_and_same_day_order(self):
        entries = rows(toolkit.SALES_FIELDS,
            ("2026-02-02", "Rep A", "C01", "visited", "yes", ""),
            ("2026-01-01", "Rep B", "C01", "visited", "no", "No current need"),
            ("2026-02-02", "Rep A", "C02", "visited", "no", "Price"),
            ("2026-02-02", "Rep A", "C02", "visited", "no", "Price"),
            ("2026-02-02", "Rep A", "C03", "not_visited", "no", ""),
            ("2026-02-03", "Rep A", "C04", "visited", "no", ""),
        )
        report = toolkit.sales_report(entries, "2026-02")[0]
        self.assertEqual((report["first_visits"], report["revisits"], report["unvisited"], report["sales"]), (2, 2, 1, 1))
        self.assertEqual(report["distinct_visited_customers"], 3)
        self.assertEqual(json.loads(report["no_sale_reasons_json"]), {"Price": 2})
        self.assertEqual(report["no_sale_reason_missing"], 1)

    def test_unvisited_does_not_start_visit_history(self):
        report = toolkit.sales_report(rows(toolkit.SALES_FIELDS,
            ("2026-01-01", "Rep A", "C01", "not_visited", "no", ""),
            ("2026-01-02", "Rep A", "C01", "visited", "yes", "")))
        self.assertEqual(report[0]["first_visits"], 1)

    def test_invalid_sale(self):
        with self.assertRaisesRegex(toolkit.InputError, "unvisited row"):
            toolkit.sales_report(rows(toolkit.SALES_FIELDS,
                ("2026-01-02", "Rep A", "C01", "not_visited", "yes", "")))


class WarehouseTests(unittest.TestCase):
    def test_decimal_balance_with_history(self):
        report = toolkit.warehouse_report(rows(toolkit.WAREHOUSE_FIELDS,
            ("2026-02-02", "SKU-A", "issue", "1.25", "R3"),
            ("2026-01-01", "SKU-A", "opening", "10.5", "R1"),
            ("2026-01-02", "SKU-A", "receipt", "2.25", "R2"),
            ("2026-02-03", "SKU-A", "adjustment_in", "0.5", "R4"),
            ("2026-02-04", "SKU-A", "adjustment_out", "1", "R5"),
        ), "2026-02")[0]
        self.assertEqual(report["opening_qty"], Decimal("12.75"))
        self.assertEqual(report["closing_qty"], Decimal("11"))
        self.assertEqual(report["transactions"], 3)

    def test_negative_balance_is_rejected(self):
        with self.assertRaisesRegex(toolkit.InputError, "negative stock"):
            toolkit.warehouse_report(rows(toolkit.WAREHOUSE_FIELDS,
                ("2026-01-01", "SKU-A", "issue", "1", "R1")))

    def test_opening_is_unique_and_first(self):
        with self.assertRaisesRegex(toolkit.InputError, "first transaction"):
            toolkit.warehouse_report(rows(toolkit.WAREHOUSE_FIELDS,
                ("2026-01-01", "SKU-A", "receipt", "3", "R1"),
                ("2026-02-01", "SKU-A", "opening", "4", "R2")))

    def test_invalid_quantity(self):
        for qty in ("-1", "NaN", "Infinity", "1e5", "0"):
            with self.subTest(qty=qty), self.assertRaises(toolkit.InputError):
                toolkit.warehouse_report(rows(toolkit.WAREHOUSE_FIELDS,
                    ("2026-01-01", "SKU-A", "receipt", qty, "R1")))


class CliTests(unittest.TestCase):
    def test_all_example_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            for command in ("attendance", "sales", "warehouse"):
                dest = Path(tmp) / f"{command}.csv"
                run = subprocess.run(
                    [sys.executable, str(ROOT / "operations_toolkit.py"), command,
                     str(ROOT / f"sample_{command}.csv"), "--out", str(dest)],
                    capture_output=True, text=True,
                )
                self.assertEqual(run.returncode, 0, run.stderr)
                with dest.open(encoding="utf-8-sig", newline="") as stream:
                    self.assertGreater(len(list(csv.DictReader(stream))), 0)

    def test_bad_csv_does_not_overwrite_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "bad.csv"
            dest = Path(tmp) / "existing.csv"
            src.write_text("date,employee\n2026-01-01,Staff A\n", encoding="utf-8")
            dest.write_text("original", encoding="utf-8")
            self.assertEqual(toolkit.main(["attendance", str(src), "--out", str(dest), "--force"]), 2)
            self.assertEqual(dest.read_text(encoding="utf-8"), "original")

    def test_same_input_and_output_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "source.csv"
            src.write_text("original", encoding="utf-8")
            self.assertEqual(toolkit.main(["sales", str(src), "--out", str(src), "--force"]), 2)
            self.assertEqual(src.read_text(encoding="utf-8"), "original")

    def test_formula_like_text_is_neutralized(self):
        for value in ("=1+1", "+cmd", "-cmd", "@test"):
            self.assertEqual(toolkit.safe_cell(value), "'" + value)
        self.assertEqual(toolkit.safe_cell(Decimal("1.50")), "1.50")

    def test_invalid_calendar_date_rejected(self):
        with self.assertRaisesRegex(toolkit.InputError, "invalid calendar"):
            toolkit.parse_date("2026-02-30", 2)


if __name__ == "__main__":
    unittest.main()
