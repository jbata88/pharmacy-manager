from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


class ORM(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# ---- auth / users ----
class LoginIn(BaseModel):
    username: str
    password: str


class UserOut(ORM):
    id: int
    username: str
    full_name: str
    role: str
    active: bool
    must_change_password: bool


class MeOut(UserOut):
    data_id: str = ""  # changes when all data is cleared (Start fresh, Falcon go-live)


class LoginOut(BaseModel):
    token: str
    user: MeOut


class ChangePasswordIn(BaseModel):
    current_password: str
    new_password: str = Field(min_length=6)


class UserCreate(BaseModel):
    username: str = Field(min_length=2, max_length=50)
    full_name: str = ""
    password: str = Field(min_length=6)
    role: str = Field(pattern="^(admin|user)$")


class UserUpdate(BaseModel):
    full_name: str | None = None
    role: str | None = Field(default=None, pattern="^(admin|user)$")
    active: bool | None = None
    reset_password: str | None = Field(default=None, min_length=6)


# ---- suppliers ----
class SupplierIn(BaseModel):
    name: str = Field(min_length=1)
    code: str = ""  # Dealer No; empty = keep / next number
    phone: str = ""
    notes: str = ""
    active: bool = True


class SupplierOut(ORM, SupplierIn):
    id: int
    invoice_count: int = 0


# ---- products ----
class UnitIn(BaseModel):
    id: int | None = None
    name: str = Field(min_length=1)
    factor: int = Field(ge=1)
    sell_price_fils: int = Field(ge=0)


class UnitOut(ORM, UnitIn):
    id: int


class ProductIn(BaseModel):
    name: str = Field(min_length=1)
    generic_name: str = ""
    form: str = ""
    strength: str = ""
    manufacturer: str = ""
    category: str = ""
    base_unit_name: str = "piece"
    tax_rate_bp: int = Field(default=0, ge=0, le=10_000)
    reorder_level: int = Field(default=0, ge=0)
    prescription_only: bool = False
    active: bool = True
    supplier_id: int | None = None
    cost_price_fils: int = Field(default=0, ge=0)
    location: str = ""
    expiry_warning_days: int = Field(default=0, ge=0)
    classification: str = ""
    dosage: str = ""
    precautions: str = ""
    interactions: str = ""
    remarks: str = ""
    units: list[UnitIn] = Field(min_length=1)
    barcodes: list[str] = []
    qr_codes: list[str] | None = None  # None: keep the item's QR codes as they are


class ProductOut(ORM):
    id: int
    name: str
    generic_name: str
    form: str
    strength: str
    manufacturer: str
    category: str
    base_unit_name: str
    tax_rate_bp: int
    reorder_level: int
    prescription_only: bool
    active: bool
    supplier_id: int | None = None
    cost_price_fils: int = 0
    location: str = ""
    expiry_warning_days: int = 0
    classification: str = ""
    dosage: str = ""
    precautions: str = ""
    interactions: str = ""
    remarks: str = ""
    units: list[UnitOut]
    barcodes: list[str]
    qr_codes: list[str] = []
    last_cost_fils: int = 0  # per base unit: last purchase price, else batch cost, else card cost
    qty_on_hand: int = 0  # all stock, including expired batches
    sellable_qty: int = 0  # unexpired stock only
    nearest_expiry: date | None = None  # earliest expiry among unexpired stock


# ---- batches / stock ----
class BatchOut(ORM):
    id: int
    product_id: int
    product_name: str
    batch_no: str
    expiry_date: date | None
    qty_on_hand: int
    cost_per_base_fils: int
    days_to_expiry: int | None


class MovementOut(ORM):
    id: int
    batch_id: int
    qty: int
    kind: str
    ref_type: str
    ref_id: int | None
    note: str
    created_at: datetime


class OpeningStockIn(BaseModel):
    product_id: int
    batch_no: str = ""
    expiry_date: date | None = None
    base_qty: int = Field(gt=0)
    cost_per_base_fils: int = Field(ge=0)
    note: str = ""


# ---- purchases ----
class PurchaseLineIn(BaseModel):
    product_id: int
    unit_id: int
    qty: int = Field(gt=0)
    bonus_qty: int = Field(default=0, ge=0)
    unit_cost_fils: int = Field(ge=0)
    batch_no: str = ""
    expiry_date: date | None = None
    new_sell_price_fils: int | None = Field(default=None, ge=0)  # updates the unit's shelf price
    discount_fils: int = Field(default=0, ge=0)


class PurchaseIn(BaseModel):
    supplier_id: int
    invoice_no: str = ""
    invoice_date: date
    notes: str = ""
    payment_method: str = Field(default="credit", pattern="^(cash|credit)$")
    discount_fils: int = Field(default=0, ge=0)
    lines: list[PurchaseLineIn] = Field(min_length=1)


class PurchaseLineOut(ORM):
    id: int
    product_id: int
    product_name: str
    unit_name: str
    batch_no: str
    expiry_date: date | None
    qty: int
    bonus_qty: int
    unit_cost_fils: int
    discount_fils: int = 0
    line_total_fils: int


class PurchaseOut(ORM):
    id: int
    supplier_id: int
    supplier_name: str
    invoice_no: str
    invoice_date: date
    total_fils: int
    notes: str
    payment_method: str = "credit"
    discount_fils: int = 0
    tax_fils: int = 0
    created_at: datetime
    lines: list[PurchaseLineOut] = []
    warnings: list[str] = []


# ---- sales ----
class SaleLineIn(BaseModel):
    product_id: int
    unit_id: int
    qty: int = Field(gt=0)
    unit_price_fils: int | None = Field(default=None, ge=0)  # defaults to the shelf price
    discount_fils: int = Field(default=0, ge=0)


class SaleIn(BaseModel):
    lines: list[SaleLineIn] = Field(min_length=1)
    payment_method: str = Field(default="cash", pattern="^(cash|card|credit)$")
    customer_name: str = ""
    notes: str = ""


class PaymentChangeIn(BaseModel):
    payment_method: str = Field(pattern="^(cash|card|credit)$")


class PaymentChange(BaseModel):
    """One correction of a saved sale's payment method."""
    user_name: str
    from_method: str
    to_method: str
    changed_at: datetime


class SaleLineOut(ORM):
    id: int
    product_id: int
    product_name: str
    unit_name: str
    batch_no: str
    expiry_date: date | None
    base_qty: int
    unit_price_fils: int
    line_total_fils: int
    tax_fils: int
    matched: bool = False  # true when a sales-history search matched this line's item


class SaleOut(ORM):
    id: int
    user_name: str
    customer_name: str
    total_fils: int
    discount_fils: int
    tax_fils: int
    payment_method: str
    status: str
    notes: str = ""
    created_at: datetime
    lines: list[SaleLineOut] = []
    payment_changes: list[PaymentChange] = []
    handed_over: bool = False  # set when a payment change touches a shift that was already handed over
