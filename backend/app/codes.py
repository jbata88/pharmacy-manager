"""Which items a typed or scanned code belongs to: the exact code, the code in other capitals, or (for a
barcode or a QR / DataMatrix pack code) the product number (GTIN) inside it."""
from sqlalchemy import func, or_, select

from .gs1 import gtin_of
from .models import Barcode


def product_ids_for_code(code: str):
    """A select of product ids whose code matches `code` (for use inside .in_())."""
    code = code.strip()
    conds = [Barcode.code == code, func.lower(Barcode.code) == code.lower()]
    g = gtin_of(code)
    if g:
        conds.append(Barcode.gtin == g)
    return select(Barcode.product_id).where(or_(*conds))
