"""Database tables.

Conventions
- Money is stored as integer fils (1 JOD = 1000 fils) to avoid rounding errors.
- Stock is stored in each product's *base unit* (its smallest sellable unit, e.g. a strip).
- Stock never changes without a StockMovement row. Batch.qty_on_hand is a cached
  sum of that batch's movements, updated in the same transaction.
- Shelf prices are tax-inclusive; tax_rate_bp is the rate in basis points (1600 = 16%).
"""
from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(50), unique=True)
    full_name: Mapped[str] = mapped_column(String(100), default="")
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(10))  # "admin" | "user"
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    must_change_password: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class UserSession(Base):
    __tablename__ = "user_sessions"
    token: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    user: Mapped[User] = relationship()


class Supplier(Base):
    __tablename__ = "suppliers"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), default="", server_default="")  # Dealer No (Falcon account code)
    name: Mapped[str] = mapped_column(String(150), unique=True)
    phone: Mapped[str] = mapped_column(String(50), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Product(Base):
    __tablename__ = "products"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), index=True)
    generic_name: Mapped[str] = mapped_column(String(200), default="", index=True)
    form: Mapped[str] = mapped_column(String(50), default="")  # tablet, syrup, cream...
    strength: Mapped[str] = mapped_column(String(50), default="")
    manufacturer: Mapped[str] = mapped_column(String(150), default="")
    category: Mapped[str] = mapped_column(String(100), default="")
    base_unit_name: Mapped[str] = mapped_column(String(30), default="piece")
    tax_rate_bp: Mapped[int] = mapped_column(Integer, default=0)
    reorder_level: Mapped[int] = mapped_column(Integer, default=0)  # in base units
    prescription_only: Mapped[bool] = mapped_column(Boolean, default=False)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    legacy_id: Mapped[str | None] = mapped_column(String(100), nullable=True, index=True)
    source: Mapped[str] = mapped_column(String(30), default="")  # "" = typed in; "catalog", "falcon"... = imported
    # Item card fields (as on Falcon's Add Item screen)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"), nullable=True)  # usual dealer
    cost_price_fils: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # reference cost per base unit
    location: Mapped[str] = mapped_column(String(100), default="", server_default="")
    expiry_warning_days: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # 0 = use the app default
    classification: Mapped[str] = mapped_column(String(100), default="", server_default="")
    dosage: Mapped[str] = mapped_column(Text, default="", server_default="")
    precautions: Mapped[str] = mapped_column(Text, default="", server_default="")
    interactions: Mapped[str] = mapped_column(Text, default="", server_default="")
    remarks: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)

    units: Mapped[list["ProductUnit"]] = relationship(
        back_populates="product", cascade="all, delete-orphan", order_by="ProductUnit.factor"
    )
    barcodes: Mapped[list["Barcode"]] = relationship(back_populates="product", cascade="all, delete-orphan",
                                                     order_by="Barcode.id")
    batches: Mapped[list["Batch"]] = relationship(back_populates="product")


class ProductUnit(Base):
    """A sellable/purchasable packaging level. factor = how many base units it holds."""

    __tablename__ = "product_units"
    __table_args__ = (UniqueConstraint("product_id", "name"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    name: Mapped[str] = mapped_column(String(30))
    factor: Mapped[int] = mapped_column(Integer)
    sell_price_fils: Mapped[int] = mapped_column(Integer, default=0)
    product: Mapped[Product] = relationship(back_populates="units")


class Barcode(Base):
    __tablename__ = "barcodes"
    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    unit_id: Mapped[int | None] = mapped_column(ForeignKey("product_units.id"), nullable=True)
    kind: Mapped[str] = mapped_column(String(10), default="barcode")  # barcode | qr
    gtin: Mapped[str | None] = mapped_column(String(14), nullable=True, index=True)  # set from the code (see gs1.py)
    product: Mapped[Product] = relationship(back_populates="barcodes")


from sqlalchemy import event  # noqa: E402


@event.listens_for(Barcode, "before_insert")
@event.listens_for(Barcode, "before_update")
def _barcode_gtin(_mapper, _conn, b: "Barcode") -> None:
    from .gs1 import gtin_of, parse
    b.gtin = gtin_of(b.code)
    if b.kind is None:  # imported codes (Falcon, drug list): a full GS1 pack code is a QR / DataMatrix code
        b.kind = "qr" if parse(b.code) and len(b.code.strip()) > 16 else "barcode"


class Batch(Base):
    __tablename__ = "batches"
    __table_args__ = (UniqueConstraint("product_id", "batch_no", "expiry_date"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    batch_no: Mapped[str] = mapped_column(String(60), default="")
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True, index=True)
    cost_per_base_fils: Mapped[int] = mapped_column(Integer, default=0)
    qty_on_hand: Mapped[int] = mapped_column(Integer, default=0)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"), nullable=True)
    received_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    product: Mapped[Product] = relationship(back_populates="batches")


class StockMovement(Base):
    __tablename__ = "stock_movements"
    id: Mapped[int] = mapped_column(primary_key=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"), index=True)
    qty: Mapped[int] = mapped_column(Integer)  # +in / -out, base units
    kind: Mapped[str] = mapped_column(String(20))  # purchase, sale, opening, adjustment, ...
    ref_type: Mapped[str] = mapped_column(String(20), default="")
    ref_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    note: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
    batch: Mapped[Batch] = relationship()


class PurchaseInvoice(Base):
    __tablename__ = "purchase_invoices"
    id: Mapped[int] = mapped_column(primary_key=True)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("suppliers.id"))
    invoice_no: Mapped[str] = mapped_column(String(60), default="")
    invoice_date: Mapped[date] = mapped_column(Date)
    total_fils: Mapped[int] = mapped_column(Integer, default=0)
    notes: Mapped[str] = mapped_column(Text, default="")
    payment_method: Mapped[str] = mapped_column(String(20), default="credit", server_default="credit")  # cash | credit
    discount_fils: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # invoice discount
    tax_fils: Mapped[int] = mapped_column(Integer, default=0, server_default="0")  # tax added on top (prices are before tax)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    supplier: Mapped[Supplier] = relationship()
    lines: Mapped[list["PurchaseLine"]] = relationship(back_populates="invoice", cascade="all, delete-orphan")


class PurchaseLine(Base):
    __tablename__ = "purchase_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("purchase_invoices.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    unit_id: Mapped[int] = mapped_column(ForeignKey("product_units.id"))
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"))
    qty: Mapped[int] = mapped_column(Integer)  # in the chosen unit
    bonus_qty: Mapped[int] = mapped_column(Integer, default=0)  # free goods, same unit
    unit_cost_fils: Mapped[int] = mapped_column(Integer)
    discount_fils: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    line_total_fils: Mapped[int] = mapped_column(Integer)  # qty x cost - line discount
    invoice: Mapped[PurchaseInvoice] = relationship(back_populates="lines")
    product: Mapped[Product] = relationship()
    unit: Mapped[ProductUnit] = relationship()
    batch: Mapped[Batch] = relationship()


class Sale(Base):
    __tablename__ = "sales"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    customer_name: Mapped[str] = mapped_column(String(150), default="")
    total_fils: Mapped[int] = mapped_column(Integer, default=0)
    discount_fils: Mapped[int] = mapped_column(Integer, default=0)
    tax_fils: Mapped[int] = mapped_column(Integer, default=0)
    payment_method: Mapped[str] = mapped_column(String(20), default="cash")
    status: Mapped[str] = mapped_column(String(10), default="completed")  # completed | void
    notes: Mapped[str] = mapped_column(Text, default="", server_default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
    user: Mapped[User] = relationship()
    lines: Mapped[list["SaleLine"]] = relationship(back_populates="sale", cascade="all, delete-orphan")


class SaleLine(Base):
    """One row per batch used. A scanned item split across two batches makes two rows."""

    __tablename__ = "sale_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    sale_id: Mapped[int] = mapped_column(ForeignKey("sales.id"))
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    unit_id: Mapped[int] = mapped_column(ForeignKey("product_units.id"))
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"))
    base_qty: Mapped[int] = mapped_column(Integer)
    unit_price_fils: Mapped[int] = mapped_column(Integer)  # per chosen unit, tax-inclusive
    line_total_fils: Mapped[int] = mapped_column(Integer)  # after discount, tax-inclusive
    tax_fils: Mapped[int] = mapped_column(Integer, default=0)
    cost_fils: Mapped[int] = mapped_column(Integer, default=0)
    sale: Mapped[Sale] = relationship(back_populates="lines")
    product: Mapped[Product] = relationship()
    unit: Mapped[ProductUnit] = relationship()
    batch: Mapped[Batch] = relationship()


class AuditLog(Base):
    __tablename__ = "audit_log"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    action: Mapped[str] = mapped_column(String(50))
    entity: Mapped[str] = mapped_column(String(50), default="")
    entity_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    detail: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)


class DayClosing(Base):
    """End-of-day record. While a day has status "closed", no sales, purchases,
    voids or stock entries can be made for that date."""

    __tablename__ = "day_closings"
    id: Mapped[int] = mapped_column(primary_key=True)
    business_date: Mapped[date] = mapped_column(Date, unique=True, index=True)
    status: Mapped[str] = mapped_column(String(10), default="closed")  # closed | reopened
    closed_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    closed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    sales_count: Mapped[int] = mapped_column(Integer, default=0)
    return_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    returns_fils: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    cash_refund_fils: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    purchase_returns_fils: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    void_count: Mapped[int] = mapped_column(Integer, default=0)
    total_fils: Mapped[int] = mapped_column(Integer, default=0)
    cash_fils: Mapped[int] = mapped_column(Integer, default=0)
    card_fils: Mapped[int] = mapped_column(Integer, default=0)
    credit_fils: Mapped[int] = mapped_column(Integer, default=0)
    tax_fils: Mapped[int] = mapped_column(Integer, default=0)
    gross_profit_fils: Mapped[int] = mapped_column(Integer, default=0)
    purchases_fils: Mapped[int] = mapped_column(Integer, default=0)
    purchase_count: Mapped[int] = mapped_column(Integer, default=0)
    discount_fils: Mapped[int] = mapped_column(Integer, default=0)
    void_fils: Mapped[int] = mapped_column(Integer, default=0)
    opening_cash_fils: Mapped[int] = mapped_column(Integer, default=0)
    counted_cash_fils: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    reopened_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reopened_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closer: Mapped[User] = relationship(foreign_keys=[closed_by])


class Setting(Base):
    __tablename__ = "settings"
    key: Mapped[str] = mapped_column(String(50), primary_key=True)
    value: Mapped[str] = mapped_column(Text, default="")


class YearClosing(Base):
    """Year-end record. A closed year refuses new sales, purchases, voids and day reopening."""

    __tablename__ = "year_closings"
    id: Mapped[int] = mapped_column(primary_key=True)
    year: Mapped[int] = mapped_column(Integer, unique=True, index=True)
    status: Mapped[str] = mapped_column(String(10), default="closed")  # closed | reopened
    closed_by: Mapped[int] = mapped_column(ForeignKey("users.id"))
    closed_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now)
    # Last day covered. Before 31 December when the year was closed early; empty (older rows) = the whole year.
    closed_through: Mapped[date | None] = mapped_column(Date, nullable=True)
    summary_json: Mapped[str] = mapped_column(Text, default="{}")  # totals, months, stock at year end
    backup_path: Mapped[str] = mapped_column(String(500), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    reopened_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    reopened_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    closer: Mapped[User] = relationship(foreign_keys=[closed_by])


class LegacyHistory(Base):
    """Invoice lines copied from the old system (Falcon) for reports and reorder advice.

    Kept apart from sales/purchases: these rows never change stock or day totals.
    kind: sale, sale_return, purchase, purchase_return, stock_in, stock_out.
    """

    __tablename__ = "legacy_history"
    id: Mapped[int] = mapped_column(primary_key=True)
    source: Mapped[str] = mapped_column(String(30), default="falcon")
    kind: Mapped[str] = mapped_column(String(20), index=True)
    doc_no: Mapped[str] = mapped_column(String(40), default="")
    doc_date: Mapped[date] = mapped_column(Date, index=True)
    doc_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("products.id"), nullable=True, index=True)
    item_code: Mapped[str] = mapped_column(String(64), default="")
    item_name: Mapped[str] = mapped_column(String(200), default="")
    qty: Mapped[float] = mapped_column(Float, default=0)  # boxes; Falcon allows part boxes
    bonus_qty: Mapped[float] = mapped_column(Float, default=0)
    unit_price_fils: Mapped[int] = mapped_column(Integer, default=0)
    line_total_fils: Mapped[int] = mapped_column(Integer, default=0)  # after discount, tax-inclusive
    tax_fils: Mapped[int] = mapped_column(Integer, default=0)
    expiry_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"), nullable=True)
    payment: Mapped[str] = mapped_column(String(30), default="")
    user_code: Mapped[str] = mapped_column(String(20), default="")


class StockDoc(Base):
    """Return Sales, Return Purchase and IN/OUT vouchers (as in Falcon).

    kind: sale_return (stock in, money back to the customer), purchase_return (stock out, back to a dealer),
    stock_in (IN voucher, e.g. from another pharmacy), stock_out (OUT voucher).
    doc_no counts separately for each kind.
    """

    __tablename__ = "stock_docs"
    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20), index=True)
    doc_no: Mapped[int] = mapped_column(Integer)
    doc_date: Mapped[date] = mapped_column(Date)
    payment_method: Mapped[str] = mapped_column(String(20), default="")  # cash | card | credit ("" for vouchers)
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("suppliers.id"), nullable=True)
    party: Mapped[str] = mapped_column(String(150), default="")  # customer name / other pharmacy
    original_no: Mapped[str] = mapped_column(String(60), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    discount_fils: Mapped[int] = mapped_column(Integer, default=0)
    total_fils: Mapped[int] = mapped_column(Integer, default=0)  # after discount
    tax_fils: Mapped[int] = mapped_column(Integer, default=0)
    cost_fils: Mapped[int] = mapped_column(Integer, default=0)  # stock value moved
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
    supplier: Mapped[Supplier | None] = relationship()
    user: Mapped[User] = relationship()
    lines: Mapped[list["StockDocLine"]] = relationship(back_populates="doc", cascade="all, delete-orphan")


class StockDocLine(Base):
    __tablename__ = "stock_doc_lines"
    id: Mapped[int] = mapped_column(primary_key=True)
    doc_id: Mapped[int] = mapped_column(ForeignKey("stock_docs.id"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"))
    unit_id: Mapped[int] = mapped_column(ForeignKey("product_units.id"))
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"))
    base_qty: Mapped[int] = mapped_column(Integer)  # charged quantity, base units
    bonus_base_qty: Mapped[int] = mapped_column(Integer, default=0)  # free quantity, base units
    sale_line_id: Mapped[int | None] = mapped_column(ForeignKey("sale_lines.id"), nullable=True, index=True)  # return sales: the sale it came from
    unit_price_fils: Mapped[int] = mapped_column(Integer, default=0)  # per chosen unit
    line_total_fils: Mapped[int] = mapped_column(Integer, default=0)  # after its share of the discount
    tax_fils: Mapped[int] = mapped_column(Integer, default=0)
    cost_fils: Mapped[int] = mapped_column(Integer, default=0)
    doc: Mapped[StockDoc] = relationship(back_populates="lines")
    sale_line: Mapped["SaleLine | None"] = relationship()
    product: Mapped[Product] = relationship()
    unit: Mapped[ProductUnit] = relationship()
    batch: Mapped[Batch] = relationship()


class CashTally(Base):
    """Falcon's Tally Amounts: a user counts the cash drawer and hands it to another user (shift change).
    expected_cash_fils = that user's cash sales minus cash refunds since their last tally that day."""

    __tablename__ = "cash_tallies"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"))
    to_user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    business_date: Mapped[date] = mapped_column(Date, index=True)
    counted_fils: Mapped[int] = mapped_column(Integer, default=0)
    expected_cash_fils: Mapped[int] = mapped_column(Integer, default=0)
    card_fils: Mapped[int] = mapped_column(Integer, default=0)
    credit_fils: Mapped[int] = mapped_column(Integer, default=0)
    notes: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.now, index=True)
