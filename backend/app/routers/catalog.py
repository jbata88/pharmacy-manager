"""Admin: import a drug catalog file (JFDA price list, a Falcon export, any Excel/CSV list) as products without stock."""
import base64
import binascii
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .. import catalog
from ..backup import backup_now
from ..db import get_db
from ..models import Product, User
from ..security import admin_user, audit

router = APIRouter(prefix="/api/catalog", tags=["catalog"])

MAX_BYTES = 30 * 1024 * 1024
BUILTIN = Path(__file__).resolve().parent.parent / "data" / "jordan-drug-catalog.xlsx"


class ImportIn(BaseModel):
    builtin: bool = False                  # use the Jordan drug list that comes with the app
    filename: str = ""
    data_b64: str = ""
    header_row: int | None = None          # 0-based; guessed when missing
    mapping: dict[str, int] | None = None  # field -> column index; guessed when missing
    source: str = Field(default="catalog", max_length=20)
    tax_rate_bp: int = Field(default=0, ge=0, le=10_000)
    unit_name: str = Field(default="box", min_length=1, max_length=30)
    fill_blanks: bool = True
    update_prices: bool = False
    skip_without_price: bool = False


def _load(body: ImportIn):
    if body.builtin:
        if not BUILTIN.exists():
            raise HTTPException(404, "The Jordan drug list is missing from this copy of the app")
        body.filename, data = BUILTIN.name, BUILTIN.read_bytes()
    else:
        try:
            data = base64.b64decode(body.data_b64, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(400, "The file could not be read")
        if not data:
            raise HTTPException(400, "Choose a file first")
    if len(data) > MAX_BYTES:
        raise HTTPException(400, "The file is too large (30 MB at most)")
    try:
        rows = catalog.read_rows(body.filename, data)
    except ImportError as e:
        raise HTTPException(500, f"A component for reading this file type is missing ({e.name}). "
                                 "Run run.bat once to install it.")
    except Exception as e:  # corrupt or unsupported file
        raise HTTPException(400, f"This file could not be read as Excel or CSV: {e}")
    if not rows:
        raise HTTPException(400, "The file is empty")
    header_row = body.header_row if body.header_row is not None else catalog.find_header(rows)
    if not 0 <= header_row < len(rows):
        raise HTTPException(400, "Header row is outside the file")
    headers = rows[header_row]
    mapping = catalog.guess_mapping(headers) if body.mapping is None else \
        {f: i for f, i in body.mapping.items() if f in catalog.FIELDS and i is not None and 0 <= i < len(headers)}
    if "name" not in mapping:
        raise HTTPException(400, "Choose which column holds the trade name")
    return rows, header_row, headers, mapping


def _run(body: ImportIn, db: Session):
    rows, header_row, headers, mapping = _load(body)
    items = catalog.to_items(rows, header_row, mapping)
    res = catalog.merge(db, items, source=body.source.strip() or "catalog", tax_rate_bp=body.tax_rate_bp,
                        unit_name=body.unit_name.strip(), fill_blanks=body.fill_blanks,
                        update_prices=body.update_prices, skip_without_price=body.skip_without_price)
    return {
        "header_row": header_row, "headers": headers, "mapping": mapping,
        "fields": [{"key": f, "label": catalog.FIELD_LABELS[f]} for f in catalog.FIELDS],
        "first_rows": rows[header_row + 1:header_row + 6],
        "top_rows": rows[:min(header_row + 1, 30)],
        "result": res.__dict__,
    }


@router.post("/preview")
def preview(body: ImportIn, _: User = Depends(admin_user), db: Session = Depends(get_db)):
    """What an import would do. Nothing is saved."""
    try:
        return _run(body, db)
    finally:
        db.rollback()


@router.post("/import")
def do_import(body: ImportIn, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    backup_now(copy_extra=False)  # safety copy of the data as it was before the import
    out = _run(body, db)
    r = out["result"]
    audit(db, admin, "catalog_import", "product", None,
          f"{body.filename}: {r['added']} added, {r['matched']} already there ({r['filled']} completed, "
          f"{r['prices_updated']} prices updated)")
    db.commit()
    return out


@router.get("/summary")
def summary(_: User = Depends(admin_user), db: Session = Depends(get_db)):
    rows = db.execute(select(Product.source, func.count()).group_by(Product.source)).all()
    return {(s or "typed in"): n for s, n in rows}
