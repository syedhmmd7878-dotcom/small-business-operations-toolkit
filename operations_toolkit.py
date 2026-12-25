#!/usr/bin/env python3
"""Local, CSV-based attendance, field sales and warehouse reporting."""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

VERSION = "0.1.0"

ATTENDANCE_FIELDS = ("date", "employee", "status", "work_type", "in_time", "out_time", "break_minutes")
SALES_FIELDS = ("date", "executive", "customer_id", "visit_status", "sale_done", "no_sale_reason")
WAREHOUSE_FIELDS = ("date", "sku", "transaction_type", "quantity", "reference")

ATTENDANCE_OUTPUT = ("month", "employee", "present", "half_day", "absent", "leave",
    "office_days", "field_days", "late_arrivals", "early_departures",
    "incomplete_timing_days", "days_with_net_time", "net_work_minutes")
SALES_OUTPUT = ("month", "executive", "first_visits", "revisits", "unvisited",
    "sales", "distinct_visited_customers", "no_sale_reason_missing", "no_sale_reasons_json")
WAREHOUSE_OUTPUT = ("month", "sku", "opening_qty", "received_qty", "issued_qty",
    "adjustment_in_qty", "adjustment_out_qty", "closing_qty", "transactions")


class InputError(ValueError):
    """An invalid input row or configuration."""


def read_csv(path: Path, required: tuple[str, ...]) -> list[tuple[int, dict[str, str]]]:
    """Reject malformed rows rather than silently dropping data."""
    rows = []
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, strict=True)
        if reader.fieldnames is None:
            raise InputError("CSV has no header")
        if len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise InputError("CSV contains duplicate header names")
        missing = set(required) - set(reader.fieldnames)
        if missing:
            raise InputError(f"Missing columns: {', '.join(sorted(missing))}")
        for row in reader:
            line = reader.line_num
            if None in row or any(value is None for value in row.values()):
                raise InputError(f"Line {line}: wrong number of CSV fields")
            cleaned = {key: value.strip() for key, value in row.items()}
            if any(cleaned.values()):
                rows.append((line, cleaned))
    return rows


def fail(line: int, message: str) -> None:
    raise InputError(f"Line {line}: {message}")


def required_value(row: dict[str, str], key: str, line: int) -> str:
    value = row[key]
    if not value:
        fail(line, f"{key} must not be blank")
    return value


def parse_date(value: str, line: int) -> date:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        fail(line, "date must use YYYY-MM-DD")
    try:
        return date.fromisoformat(value)
    except ValueError:
        fail(line, f"invalid calendar date: {value}")


def parse_month(value: str) -> str:
    if not re.fullmatch(r"\d{4}-\d{2}", value):
        raise argparse.ArgumentTypeError("month must use YYYY-MM")
    try:
        date.fromisoformat(value + "-01")
    except ValueError as exc:
        raise argparse.ArgumentTypeError("invalid calendar month") from exc
    return value


def month_of(day: date) -> str:
    return day.isoformat()[:7]


def clock_minutes(value: str) -> int:
    if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", value):
        raise ValueError("time must use 24-hour HH:MM")
    h, m = map(int, value.split(":"))
    return h * 60 + m


def optional_clock(value: str, line: int, key: str) -> int | None:
    if not value:
        return None
    try:
        return clock_minutes(value)
    except ValueError as exc:
        fail(line, f"{key}: {exc}")


def selected(month: str, filter_month: str | None) -> bool:
    return filter_month is None or month == filter_month


def attendance_report(rows, month=None, late_after=None, early_before=None):
    grouped = defaultdict(Counter)
    seen = set()
    for line, record in rows:
        day = parse_date(record["date"], line)
        employee = required_value(record, "employee", line)
        identity = (day, employee)
        if identity in seen:
            fail(line, f"duplicate attendance record for {employee} on {day}")
        seen.add(identity)
        status = record["status"].lower()
        work = record["work_type"].lower()
        if status not in {"present", "half_day", "absent", "leave"}:
            fail(line, "status must be present, half_day, absent or leave")
        active = status in {"present", "half_day"}
        if not active and any(record[key] for key in ("work_type", "in_time", "out_time", "break_minutes")):
            fail(line, "absent/leave rows must have blank work type and timing fields")
        if active and work not in {"office", "field"}:
            fail(line, "present/half_day rows require office or field work_type")
        arrive = optional_clock(record["in_time"], line, "in_time")
        depart = optional_clock(record["out_time"], line, "out_time")
        breaks = None
        if record["break_minutes"]:
            if not re.fullmatch(r"[0-9]+", record["break_minutes"]):
                fail(line, "break_minutes must be a nonnegative integer")
            breaks = int(record["break_minutes"])
            if breaks > 1440:
                fail(line, "break_minutes exceeds one day")
        if arrive is not None and depart is not None:
            if depart < arrive:
                fail(line, "out_time is before in_time; overnight shifts are not supported")
            if breaks is not None and breaks > depart - arrive:
                fail(line, "break_minutes exceeds elapsed work time")
        period = month_of(day)
        if not selected(period, month):
            continue
        stats = grouped[(period, employee)]
        stats[status] += 1
        if active:
            stats[work + "_days"] += 1
            # Threshold indicators describe recorded times, not disciplinary decisions.
            if late_after is not None and arrive is not None and arrive > late_after:
                stats["late_arrivals"] += 1
            if early_before is not None and depart is not None and depart < early_before:
                stats["early_departures"] += 1
            if None in (arrive, depart, breaks):
                stats["incomplete_timing_days"] += 1
            else:
                stats["days_with_net_time"] += 1
                stats["net_work_minutes"] += depart - arrive - breaks
    result = []
    for (period, name), stats in sorted(grouped.items()):
        output = {"month": period, "employee": name,
                  **{key: stats[key] for key in ATTENDANCE_OUTPUT[2:]}}
        if late_after is None:
            output["late_arrivals"] = ""
        if early_before is None:
            output["early_departures"] = ""
        result.append(output)
    return result


def sales_report(rows, month=None):
    validated = []
    for line, record in rows:
        day = parse_date(record["date"], line)
        executive = required_value(record, "executive", line)
        customer = required_value(record, "customer_id", line)
        status, sale = record["visit_status"].lower(), record["sale_done"].lower()
        reason = record["no_sale_reason"]
        if status not in {"visited", "not_visited"}:
            fail(line, "visit_status must be visited or not_visited")
        if sale not in {"yes", "no"}:
            fail(line, "sale_done must be yes or no")
        if status == "not_visited" and sale == "yes":
            fail(line, "an unvisited row cannot record a completed visit sale")
        if sale == "yes" and reason:
            fail(line, "a completed sale must not have a no-sale reason")
        validated.append((day, line, executive, customer, status, sale, reason))
    seen_customers = set()
    grouped = defaultdict(Counter)
    distinct = defaultdict(set)
    reasons = defaultdict(Counter)
    # Stable file order resolves records with identical dates; input order matters.
    for day, line, executive, customer, status, sale, reason in sorted(validated):
        period = month_of(day)
        key = (period, executive)
        if status == "visited":
            first = customer not in seen_customers
            seen_customers.add(customer)
        else:
            first = False
        if not selected(period, month):
            continue
        stats = grouped[key]
        if status == "not_visited":
            stats["unvisited"] += 1
            continue
        stats["first_visits" if first else "revisits"] += 1
        distinct[key].add(customer)
        if sale == "yes":
            stats["sales"] += 1
        elif reason:
            reasons[key][reason] += 1
        else:
            stats["no_sale_reason_missing"] += 1
    result = []
    for key, stats in sorted(grouped.items()):
        period, executive = key
        result.append({
            "month": period, "executive": executive,
            **{name: stats[name] for name in ("first_visits", "revisits", "unvisited", "sales", "no_sale_reason_missing")},
            "distinct_visited_customers": len(distinct[key]),
            "no_sale_reasons_json": json.dumps(dict(sorted(reasons[key].items())), ensure_ascii=False),
        })
    return result


def parse_quantity(value: str, line: int, allow_zero: bool = False) -> Decimal:
    # Bounded fixed-point values avoid exponent/NaN/Infinity ambiguity in stock reports.
    if not re.fullmatch(r"[0-9]{1,12}(?:\.[0-9]{1,6})?", value):
        fail(line, "quantity must be a nonnegative number with up to six decimal places")
    try:
        qty = Decimal(value)
    except InvalidOperation:
        fail(line, "invalid quantity")
    if not allow_zero and qty == 0:
        fail(line, "movement quantity must be greater than zero")
    return qty


def warehouse_report(rows, month=None):
    validated = []
    mapping = {"receipt": "received_qty", "issue": "issued_qty",
               "adjustment_in": "adjustment_in_qty", "adjustment_out": "adjustment_out_qty"}
    for line, record in rows:
        day = parse_date(record["date"], line)
        sku = required_value(record, "sku", line)
        kind = record["transaction_type"].lower()
        if kind not in {"opening", *mapping}:
            fail(line, "transaction_type must be opening, receipt, issue, adjustment_in or adjustment_out")
        qty = parse_quantity(record["quantity"], line, allow_zero=kind == "opening")
        validated.append((day, line, sku, kind, qty))
    balances = defaultdict(Decimal)
    seen_skus = set()
    grouped = {}
    for day, line, sku, kind, qty in sorted(validated):
        period = month_of(day)
        key = (period, sku)
        if key not in grouped:
            grouped[key] = {"month": period, "sku": sku, "opening_qty": balances[sku],
                            **{field: Decimal(0) for field in mapping.values()},
                            "closing_qty": balances[sku], "transactions": 0}
        report = grouped[key]
        if kind == "opening":
            if sku in seen_skus:
                fail(line, f"opening quantity for {sku} must be its first transaction")
            balances[sku] = qty
            report["opening_qty"] = qty
        else:
            report[mapping[kind]] += qty
            balances[sku] += qty if kind in {"receipt", "adjustment_in"} else -qty
        if balances[sku] < 0:
            fail(line, f"negative stock for {sku} after {kind}; verify opening and movements")
        seen_skus.add(sku)
        report["transactions"] += 1
        report["closing_qty"] = balances[sku]
    return [report for (period, _), report in sorted(grouped.items()) if selected(period, month)]


def safe_cell(value):
    # Spreadsheet apps may evaluate CSV cells that start with formula prefixes.
    # Numeric values produced by this tool remain numeric.
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def write_report(path: Path, fields, rows, force=False):
    if path.exists() and not force:
        raise InputError(f"Output already exists: {path}. Use --force to replace it.")
    path.parent.mkdir(parents=True, exist_ok=True)
    # Write atomically after all data validation has completed.
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8-sig", newline="",
                                     dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            for row in rows:
                writer.writerow({key: safe_cell(value) for key, value in row.items()})
        except BaseException:
            temp.unlink(missing_ok=True)
            raise
    try:
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, help_text in (
        ("attendance", "monthly attendance and recorded-time summary"),
        ("sales", "monthly first visits, revisits, sales and reasons"),
        ("warehouse", "monthly inventory movement and balance summary"),
    ):
        sub = commands.add_parser(name, help=help_text)
        sub.add_argument("input", type=Path, help="source CSV")
        sub.add_argument("--out", required=True, type=Path, help="output CSV")
        sub.add_argument("--month", type=parse_month, help="optional YYYY-MM report period")
        sub.add_argument("--force", action="store_true", help="replace an existing output file")
        if name == "attendance":
            sub.add_argument("--late-after", help="optional HH:MM late arrival threshold")
            sub.add_argument("--early-before", help="optional HH:MM early departure threshold")
    args = parser.parse_args(argv)
    try:
        if args.input.resolve() == args.out.resolve():
            raise InputError("input and output paths must differ")
        if args.command == "attendance":
            late = clock_minutes(args.late_after) if args.late_after is not None else None
            early = clock_minutes(args.early_before) if args.early_before is not None else None
            fields = ATTENDANCE_OUTPUT
            report = attendance_report(read_csv(args.input, ATTENDANCE_FIELDS),
                                       args.month, late, early)
        elif args.command == "sales":
            fields = SALES_OUTPUT
            report = sales_report(read_csv(args.input, SALES_FIELDS), args.month)
        else:
            fields = WAREHOUSE_OUTPUT
            report = warehouse_report(read_csv(args.input, WAREHOUSE_FIELDS), args.month)
        write_report(args.out, fields, report, args.force)
    except (InputError, ValueError, OSError, csv.Error) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    print(f"Wrote {len(report)} report row(s) to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
