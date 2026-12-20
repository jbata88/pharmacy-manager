"""Excel check sheet for a Falcon trial import: Falcon's figures next to what was imported."""
from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .importer import Report

HEAD = Font(bold=True, color="FFFFFF")
FILL = PatternFill("solid", fgColor="2F5D62")
WARN = PatternFill("solid", fgColor="FCE4D6")

KIND_LABELS = {"sale": "Sales", "sale_return": "Sales returns", "purchase": "Purchases",
               "purchase_return": "Purchase returns", "stock_in": "Stock in (vouchers, conversions)",
               "stock_out": "Stock out (vouchers, conversions)"}


def _table(ws, headers: list[str], rows: list[list], widths: list[int] | None = None, start_row: int = 1) -> None:
    for i, h in enumerate(headers, 1):
        c = ws.cell(row=start_row, column=i, value=h)
        c.font, c.fill = HEAD, FILL
    for r, row in enumerate(rows, start_row + 1):
        for i, v in enumerate(row, 1):
            ws.cell(row=r, column=i, value=v)
    for i, w in enumerate(widths or [], 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = ws.cell(row=start_row + 1, column=1)


def write_check_sheet(rep: Report, path: Path) -> Path:
    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = "Falcon trial import: check sheet"
    ws["A1"].font = Font(bold=True, size=14)
    ws["A2"] = (f"Stock as of {rep.stock_date} (last day in the backup), entered as opening stock on {rep.opening_at}. "
                "Compare these figures with Falcon's own reports for the same day. The 'Stock by item' sheet has a "
                "column to write the shelf count in.")
    ws["A2"].alignment = Alignment(wrap_text=True)
    row = 4
    for title, data in (("Backup", rep.dump_info), ("What was copied", rep.counts), ("Stock", rep.stock)):
        ws.cell(row=row, column=1, value=title).font = Font(bold=True)
        row += 1
        for k, v in data.items():
            ws.cell(row=row, column=1, value=k)
            ws.cell(row=row, column=2, value=v)
            row += 1
        row += 1
    ws.cell(row=row, column=1, value="History: totals per year (JOD, after discount, tax included)").font = Font(bold=True)
    row += 1
    _table(ws, ["Year", "Type", "Falcon invoice totals", "Imported line totals", "Difference", "Lines with unknown item"],
           [[h["year"], KIND_LABELS[h["kind"]], h["falcon_jod"], h["imported_jod"],
             round(h["imported_jod"] - h["falcon_jod"], 3), h["lines_without_item"]] for h in rep.history],
           start_row=row)
    ws.freeze_panes = None
    for col, w in zip("ABCDEF", (52, 34, 22, 22, 14, 22)):
        ws.column_dimensions[col].width = w

    ws = wb.create_sheet("Stock by item")
    _table(ws, ["Falcon code", "Item", "Unit", "Falcon qty", "Imported qty", "Counted on shelf", "Expiry: qty", "Cost (JOD)",
                "Shelf price (JOD)", "Note"],
           [[r["code"], r["name"], r.get("unit", ""), r["falcon_qty"], r["imported_qty"], None, r["expiries"], r["cost_jod"],
             r["price_jod"], r["note"]]
            for r in sorted(rep.stock_rows, key=lambda r: r["name"])],
           [18, 44, 8, 11, 12, 15, 46, 11, 15, 60])
    for r in range(2, ws.max_row + 1):
        if ws.cell(row=r, column=10).value:
            for c in range(1, 11):
                ws.cell(row=r, column=c).fill = WARN

    ws = wb.create_sheet("To check")
    _table(ws, ["Falcon code", "Item", "What to check"],
           [[p["code"], p["name"], p["problem"]] for p in rep.problems], [18, 44, 90])

    ws = wb.create_sheet("Suppliers")
    _table(ws, ["Falcon account", "Name", "Phone"], [[s["code"], s["name"], s["phone"]] for s in rep.suppliers], [16, 50, 30])

    ws = wb.create_sheet("Falcon users")
    _table(ws, ["Falcon user no.", "Name"], [[u["code"], u["name"]] for u in rep.users], [16, 30])
    ws.cell(row=len(rep.users) + 3, column=1,
            value="Passwords are not copied. Create these people as users in Pharmacy Manager.")

    path = Path(path)
    wb.save(path)
    return path
