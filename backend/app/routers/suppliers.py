from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Batch, PurchaseInvoice, Supplier, User
from ..schemas import SupplierIn, SupplierOut
from ..security import admin_user, audit, current_user
from ..stock import next_supplier_code

router = APIRouter(prefix="/api/suppliers", tags=["suppliers"])


def _name_taken(db: Session, name: str, except_id: int | None = None) -> bool:
    stmt = select(Supplier.id).where(func.lower(Supplier.name) == name.lower())
    if except_id:
        stmt = stmt.where(Supplier.id != except_id)
    return db.scalar(stmt) is not None


def _code(db: Session, code: str, except_id: int | None = None) -> str:
    code = code.strip()
    if not code:
        return ""
    if not code.isdigit() or len(code) > 20:
        raise HTTPException(400, "Dealer No is a number")
    for sid, c in db.execute(select(Supplier.id, Supplier.code)):
        if sid != except_id and c and c.isdigit() and int(c) == int(code):
            raise HTTPException(409, f"Dealer No {code} is already used")
    return code


def _invoice_count(db: Session, supplier_id: int) -> int:
    return db.scalar(select(func.count()).select_from(PurchaseInvoice).where(PurchaseInvoice.supplier_id == supplier_id)) or 0


@router.get("", response_model=list[SupplierOut])
def list_suppliers(_: User = Depends(current_user), db: Session = Depends(get_db)):
    rows = db.scalars(select(Supplier).order_by(Supplier.name)).all()
    counts = dict(db.execute(select(PurchaseInvoice.supplier_id, func.count()).group_by(PurchaseInvoice.supplier_id)).all())
    return [SupplierOut.model_validate(s).model_copy(update={"invoice_count": counts.get(s.id, 0)}) for s in rows]


@router.post("", response_model=SupplierOut)
def create_supplier(body: SupplierIn, user: User = Depends(current_user), db: Session = Depends(get_db)):
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Enter the supplier's name")
    if _name_taken(db, name):
        raise HTTPException(409, f"A supplier called {name} already exists")
    s = Supplier(**body.model_dump() | {"name": name, "phone": body.phone.strip(), "code": _code(db, body.code) or next_supplier_code(db)})
    db.add(s)
    db.flush()
    audit(db, user, "create_supplier", "supplier", s.id, name)
    db.commit()
    return s


@router.put("/{supplier_id}", response_model=SupplierOut)
def update_supplier(supplier_id: int, body: SupplierIn, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    s = db.get(Supplier, supplier_id)
    if not s:
        raise HTTPException(404, "Supplier not found")
    name = body.name.strip()
    if not name:
        raise HTTPException(400, "Enter the supplier's name")
    if _name_taken(db, name, s.id):
        raise HTTPException(409, f"A supplier called {name} already exists")
    changes = []
    for k, v in (body.model_dump() | {"name": name, "phone": body.phone.strip(), "code": _code(db, body.code, s.id) or s.code}).items():
        if getattr(s, k) != v:
            changes.append(f"{k}: {getattr(s, k)} -> {v}")
            setattr(s, k, v)
    if changes:
        audit(db, admin, "update_supplier", "supplier", s.id, "; ".join(changes))
    db.commit()
    return SupplierOut.model_validate(s).model_copy(update={"invoice_count": _invoice_count(db, s.id)})


@router.delete("/{supplier_id}")
def delete_supplier(supplier_id: int, admin: User = Depends(admin_user), db: Session = Depends(get_db)):
    """Delete a supplier that was never used. One with invoices is kept for the records; deactivate it instead."""
    s = db.get(Supplier, supplier_id)
    if not s:
        raise HTTPException(404, "Supplier not found")
    n = _invoice_count(db, s.id)
    used_by_batches = db.scalar(select(func.count()).select_from(Batch).where(Batch.supplier_id == s.id))
    from ..models import LegacyHistory, Product, StockDoc
    used_by_returns = db.scalar(select(func.count()).select_from(StockDoc).where(StockDoc.supplier_id == s.id))
    used_by_falcon = db.scalar(select(LegacyHistory.id).where(LegacyHistory.supplier_id == s.id).limit(1))
    if n or used_by_batches or used_by_returns or used_by_falcon:
        raise HTTPException(409, f"{s.name} has purchases, stock or Falcon history, which must stay in the records and reports. "
                                 "Deactivate the supplier instead: it will no longer appear when entering purchases.")
    audit(db, admin, "delete_supplier", "supplier", s.id, s.name)
    db.query(Product).filter(Product.supplier_id == s.id).update({Product.supplier_id: None})  # item cards forget it
    db.delete(s)
    db.commit()
    return {"ok": True}
