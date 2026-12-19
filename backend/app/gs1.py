"""Reading pack codes: normal barcodes (EAN-13, UPC, GTIN-14) and GS1 QR / DataMatrix codes.

A GS1 QR or DataMatrix code on a medicine pack holds several fields, each starting with a number (AI):
01 = GTIN (the product, 14 digits), 17 = expiry (YYMMDD), 10 = batch, 21 = serial number.
The GTIN is the same as the pack's normal barcode (EAN-13 with a 0 in front), so a QR scan can find an
item that only has its normal barcode saved, and the other way round.
"""
from datetime import date

GS = "\x1d"  # field separator some scanners send between variable-length fields
FIXED = {"01": 14, "02": 14, "11": 6, "12": 6, "13": 6, "15": 6, "16": 6, "17": 6, "20": 2}
VARIABLE = {"10", "21", "22", "30", "240", "241", "710", "711", "712", "713", "714", "715"}


def _strip(code: str) -> str:
    code = code.strip()
    for prefix in ("]d2", "]Q3", "]C1", "]e0"):  # symbology identifiers some scanners add
        if code.startswith(prefix):
            return code[len(prefix):]
    return code.lstrip(GS)


def _yymmdd(s: str) -> date | None:
    if len(s) != 6 or not s.isdigit():
        return None
    y, m, d = 2000 + int(s[:2]), int(s[2:4]), int(s[4:])
    if not 1 <= m <= 12:
        return None
    if d == 0:  # 00 = end of that month
        nxt = date(y + (m == 12), m % 12 + 1, 1)
        return date.fromordinal(nxt.toordinal() - 1)
    try:
        return date(y, m, d)
    except ValueError:
        return None


def parse(code: str) -> dict:
    """{'gtin', 'expiry', 'batch', 'serial'} from a GS1 code; {} if it is not one."""
    s = _strip(code)
    if not (s.startswith("01") and len(s) >= 16 and s[2:16].isdigit()):
        return {}
    out: dict = {}
    i = 0
    while i < len(s):
        if s[i] == GS:
            i += 1
            continue
        ai = next((a for a in (s[i:i + 2], s[i:i + 3]) if a in FIXED or a in VARIABLE), None)
        if ai is None:
            break
        i += len(ai)
        if ai in FIXED:
            val, i = s[i:i + FIXED[ai]], i + FIXED[ai]
        else:
            end = s.find(GS, i)
            if end < 0:
                end = len(s)
            val = s[i:end][:20]
            i = end
        if ai == "01":
            out["gtin"] = val
        elif ai == "17":
            out["expiry"] = _yymmdd(val)
        elif ai == "10":
            out["batch"] = val
        elif ai == "21":
            out["serial"] = val
    return out if out.get("gtin") else {}


def gtin_of(code: str) -> str | None:
    """The 14-digit GTIN behind a code: from a GS1 QR/DataMatrix, or a plain EAN-8/UPC-12/EAN-13/GTIN-14 barcode."""
    if not code:
        return None
    g = parse(code).get("gtin")
    if g:
        return g
    s = code.strip()
    if s.isdigit() and len(s) in (8, 12, 13, 14):
        return s.zfill(14)
    return None
