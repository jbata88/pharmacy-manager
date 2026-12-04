from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..models import Supplier, User
from ..schemas import SupplierIn, SupplierOut
from ..security import admin_user, current_user

router = APIRouter(prefix="/api/suppliers", tags=["suppliers"])


@router.get("", response_model=list[SupplierOut])
def list_suppliers(_: User = Depends(current_user), db: Session = Depends(get_db)):
    return db.scalars(select(Supplier).order_by(Supplier.name)).all()


@router.post("", response_model=SupplierOut)
def create_supplier(body: SupplierIn, _: User = Depends(current_user), db: Session = Depends(get_db)):
    if db.scalar(select(Supplier).where(Supplier.name == body.name.strip())):
        raise HTTPException(409, "Supplier already exists")
    s = Supplier(**body.model_dump() | {"name": body.name.strip()})
    db.add(s)
    db.commit()
    return s


@router.put("/{supplier_id}", response_model=SupplierOut)
def update_supplier(supplier_id: int, body: SupplierIn, _: User = Depends(admin_user), db: Session = Depends(get_db)):
    s = db.get(Supplier, supplier_id)
    if not s:
        raise HTTPException(404, "Supplier not found")
    for k, v in body.model_dump().items():
        setattr(s, k, v)
    db.commit()
    return s
