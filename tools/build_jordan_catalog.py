"""Build the Jordan drug catalog (Excel) that the app's "Import drug list" page loads.

Input: a checkout of https://github.com/izzatahmed/dalil ("The Jordanian Drugs Directory"), which collects
JFDA source data: the JFDA registered-medicines workbook (June 2026, 10,628 pack rows), 175 more products
from the JFDA public price search (17 Nov 2026), prices from the JFDA search (Nov 2026), Drug Center pharmacy
website (Nov 2026), the JFDA reduced-price list (Jul 2023) and the JFDA price workbook (Dec 2020), and
barcodes from the Dec 2020 JFDA workbook and the JFDA search.

Usage: python tools/build_jordan_catalog.py /path/to/dalil backend/app/data/jordan-drug-catalog.xlsx
"""
import json
import sys
from collections import defaultdict
from pathlib import Path

import openpyxl
from openpyxl.styles import Font

# Newest official price first. Drug Center is a retailer's listed price (not verified by JFDA), so it only
# fills gaps ahead of the older official lists.
PRICE_ORDER = ["jfda-search-2026-11-17", "drugcenter-2026-11-15", "drugcenter-2026-11-03",
               "jfda-2023-07-reduced", "jfda-2020-12"]
PRICE_LABEL = {
    "jfda-search-2026-11-17": ("JFDA price search", "2026-11"),
    "drugcenter-2026-11-15": ("Drug Center website (retail)", "2026-11"),
    "drugcenter-2026-11-03": ("Drug Center website (retail)", "2026-11"),
    "jfda-2023-07-reduced": ("JFDA reduced-price list", "2023-07"),
    "jfda-2020-12": ("JFDA price list", "2020-12"),
}
HEADERS = ["Trade Name", "Scientific Name", "Strength", "Dosage Form", "Pack Size", "Manufacturer", "Agent",
           "Country", "Public Price (JOD)", "Price Source", "Price Date", "Barcode", "Catalog ID"]


def main(src: Path, out: Path) -> None:
    records = json.loads((src / "catalogue.json").read_text("utf-8"))["records"]
    records += json.loads((src / "catalogue_additions.json").read_text("utf-8"))["records"]
    prices = json.loads((src / "prices.json").read_text("utf-8"))["entries"]
    codes = json.loads((src / "barcodes.json").read_text("utf-8"))["codes"]

    best: dict[str, dict] = {}
    rank = {s: i for i, s in enumerate(PRICE_ORDER)}
    for e in prices:
        if e.get("fils", 0) <= 0 or e["sourceId"] not in rank:
            continue
        cur = best.get(e["recordId"])
        key = (rank[e["sourceId"]], "" if not e.get("effectiveDate") else "~" + e["effectiveDate"])
        if cur is None or key[0] < cur["_k"][0] or (key[0] == cur["_k"][0] and key[1] > cur["_k"][1]):
            best[e["recordId"]] = {**e, "_k": key}

    barcodes = defaultdict(list)
    for code, ids in codes.items():
        if len(ids) == 1:  # a barcode shared by several packs cannot identify one product
            barcodes[ids[0]].append(code)

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Jordan drugs"
    ws.append(HEADERS)
    for c in ws[1]:
        c.font = Font(bold=True)
    stats = defaultdict(int)
    for r in sorted(records, key=lambda r: (str(r.get("brand") or "").lower(), str(r.get("strength") or ""), str(r.get("pack") or ""))):
        p = best.get(r["id"])
        label, period = PRICE_LABEL[p["sourceId"]] if p else ("", "")
        if p:
            stats[label] += 1
        if barcodes.get(r["id"]):
            stats["with barcode"] += 1
        ws.append([
            str(r.get("brand") or "").strip(), str(r.get("scientific") or "").strip(), str(r.get("strength") or "").strip(),
            str(r.get("form") or "").strip(), str(r.get("pack") or "").strip(), str(r.get("manufacturer") or "").strip(),
            str(r.get("agent") or "").strip(), str(r.get("country") or "").strip(),
            round(p["fils"] / 1000, 3) if p else None, label, (p.get("effectiveDate") or period) if p else "",
            " ".join(sorted(barcodes.get(r["id"], []))), r["id"],
        ])
    for col, width in zip("ABCDEFGHIJKLM", (30, 40, 20, 22, 18, 30, 26, 12, 12, 26, 11, 16, 22)):
        ws.column_dimensions[col].width = width
    ws.freeze_panes = "A2"
    out.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out)
    print(f"{len(records)} rows -> {out}")
    print(f"priced: {sum(v for k, v in stats.items() if k != 'with barcode')} ({dict(stats)})")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
