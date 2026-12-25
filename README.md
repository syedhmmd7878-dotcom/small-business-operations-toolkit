# Small Business Operations Toolkit

A lightweight, local reporting toolkit for small operations teams that track attendance, field sales and warehouse movement in spreadsheets.

The project is inspired by practical reporting workflows. It uses **synthetic sample data only**: it does not contain employer records, employee details, customer contact information, account credentials or proprietary business rules.

## What it does

| Module | Monthly report |
| --- | --- |
| Attendance | Present, half-day, absent, leave, office/field days, optional login/logout indicators, incomplete timings and net work minutes |
| Field sales | First recorded visits, revisits, unvisited records, completed sales, distinct visited customers and explicit no-sale reason counts |
| Warehouse | Opening, receipts, issues, inward/outward adjustments and closing stock by SKU |

All calculations run locally in Python using the standard library; no cloud account or API key is required. CSV outputs open in spreadsheet applications.

## Quick start

Requirements: Python 3.10 or newer. No extra Python dependencies.

Clone or download the repository, open a terminal in the project directory, and run:

```sh
python operations_toolkit.py attendance sample_attendance.csv --out reports/attendance.csv --late-after 09:00 --early-before 18:00
python operations_toolkit.py sales sample_sales.csv --out reports/sales.csv --month 2026-02
python operations_toolkit.py warehouse sample_warehouse.csv --out reports/warehouse.csv
```

On Windows use `py` instead of `python` if that is your installed launcher. Add `--month YYYY-MM` to select one period. Input is always validated in full, including prior months. By default, existing outputs are protected; use `--force` only when you intend to replace an existing **report**. The source input cannot be selected as the report output.

The times above are examples, **not a suggested or organization-specific attendance policy**.

### 1. Attendance input

The exact CSV headers are:

```csv
date,employee,status,work_type,in_time,out_time,break_minutes
2026-01-02,Staff A,present,office,09:10,18:00,60
2026-01-03,Staff A,half_day,field,09:00,13:00,0
2026-01-04,Staff A,absent,,,,
```

- Dates: ISO `YYYY-MM-DD`. Times: 24-hour `HH:MM`.
- Use one row per employee per date. The employee field should be a unique stable ID or pseudonym.
- Status: `present`, `half_day`, `absent`, `leave`.
- Work type is `office` or `field` for active days; leave work/times blank for absent/leave.
- `break_minutes` is the total break duration. Use zero for a confirmed zero break; blank means unknown.
- Net time is computed only when both times and break duration are available. An incomplete timing is counted instead of inventing a value.
- Late/early indicators are optional, count recorded times against the configured thresholds (including half days), and are left blank when not configured. They are not disciplinary judgments, approved-exception checks or attendance-status calculations.
- Overnight shifts and payroll are outside this release. Review flagged rows before drawing conclusions.

### 2. Field sales input

```csv
date,executive,customer_id,visit_status,sale_done,no_sale_reason
2026-01-02,Rep A,C001,visited,no,No current requirement
2026-01-03,Rep B,C002,visited,yes,
2026-02-02,Rep B,C001,visited,yes,
```

- A stable customer ID is required. Do not use an actual contact number as the ID.
- `visit_status` is `visited` or `not_visited`; `sale_done` is `yes` or `no`.
- A customer's earliest recorded visited row is counted as first visit across all executives; later visited rows are revisits. Same-date ties use CSV row order. Unvisited rows do not count as visits or sales.
- Include previous months when calculating first visits for a selected reporting month. The tool cannot infer visits from history it was not given.
- Sales count is the number of completed sale rows, not invoice quantity or revenue.
- Reasons are counted exactly as entered for visited, non-sale rows. Missing reasons remain unknown and are separately counted. No invented sales or feedback.
- Review duplicate events before running the report; the tool treats each nonblank row as a separate event.

### 3. Warehouse input

```csv
date,sku,transaction_type,quantity,reference
2026-01-01,SKU-A,opening,10.5,DEMO-01
2026-01-03,SKU-A,receipt,2.25,DEMO-02
2026-02-02,SKU-A,issue,1.25,DEMO-03
```

- Use one stable SKU and consistent unit of measure for each item.
- Transaction types: `opening`, `receipt`, `issue`, `adjustment_in`, `adjustment_out`.
- All movement quantities must be positive; opening can be zero. Fractional quantities are supported with up to six decimal places.
- The opening entry, if used, must be the first transaction for that SKU. Otherwise its starting quantity is zero. Include historical movements for accurate month-end balances.
- Rows are processed by date and original file order; verify the order of same-day movements. Negative running stock fails validation.
- Only SKU-month combinations with recorded transactions are reported. Keep no-movement periods in your own reporting calendar if needed.
- This is single-location quantity tracking, not a stock valuation, tax, invoicing or accounting system.

## Tests and safe handling

```sh
python -m unittest -v test_operations_toolkit.py
```

The tests cover monthly totals, timing validation, missing fields, customer history, decimal inventory balance, negative stock, CSV output and formula-like text. Output is generated after validating the complete input. Formula-like string fields are prefixed with an apostrophe to reduce spreadsheet formula-execution risk; always treat externally received spreadsheets and CSV files carefully.

## Example data and privacy

The three `sample_*.csv` files are entirely synthetic. Use copies of the sample templates with the documented column names and your own approved policies. Run your private source files on your own computer, keep them out of Git, and do not post them in public issues.

## Status and roadmap

This is an early, tested command-line release. Planned improvements: configurable attendance exceptions, optional movement reconciliation, richer filtering and a simple browser interface. It does not replace a payroll, accounting, CRM or inventory system of record.

Feedback and reproducible bug reports are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).

## License

MIT — see [LICENSE](LICENSE).
