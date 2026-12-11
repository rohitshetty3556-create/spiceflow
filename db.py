import os
from datetime import datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    create_engine, String, Integer, DateTime, Numeric, ForeignKey, Text,
    Boolean, Index, func, select
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker
from dotenv import load_dotenv

load_dotenv()


def _get_database_url():
    url = os.getenv("DATABASE_URL")
    if url:
        return url
    if os.path.exists("spiceflow.db"):
        return "sqlite:///spiceflow.db"
    if os.path.exists("demo.db"):
        import shutil
        import tempfile
        target = os.path.join(tempfile.gettempdir(), "spiceflow_demo.db")
        if not os.path.exists(target):
            shutil.copy2("demo.db", target)
        return "sqlite:///" + target
    return "sqlite:///spiceflow.db"


DATABASE_URL = _get_database_url()
connect_args = {"check_same_thread": False} if DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(DATABASE_URL, pool_pre_ping=True, connect_args=connect_args)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

QTY_Q = Decimal("0.001")
MONEY_Q = Decimal("0.01")


class Base(DeclarativeBase):
    pass


class Item(Base):
    __tablename__ = "items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(160), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    base_unit: Mapped[str] = mapped_column(String(20), default="kg", nullable=False)
    reorder_level: Mapped[Decimal] = mapped_column(Numeric(18, 3), default=0)
    pack_kg: Mapped[Decimal] = mapped_column(Numeric(18, 3), default=0)
    parent_id: Mapped[Optional[int]] = mapped_column(ForeignKey("items.id"), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class BomLine(Base):
    __tablename__ = "bom_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("items.id"), nullable=False)
    ingredient_id: Mapped[int] = mapped_column(ForeignKey("items.id"), nullable=False)
    pct: Mapped[Decimal] = mapped_column(Numeric(7, 3), nullable=False)


class StockMovement(Base):
    __tablename__ = "stock_movements"
    __table_args__ = (Index("ix_stock_item_lot", "item_id", "lot_no"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    movement_type: Mapped[str] = mapped_column(String(30), nullable=False)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), nullable=False)
    lot_no: Mapped[str] = mapped_column(String(80), default="", nullable=False)
    qty_in: Mapped[Decimal] = mapped_column(Numeric(18, 3), default=0, nullable=False)
    qty_out: Mapped[Decimal] = mapped_column(Numeric(18, 3), default=0, nullable=False)
    unit_cost: Mapped[Decimal] = mapped_column(Numeric(18, 4), default=0, nullable=False)
    reference: Mapped[str] = mapped_column(String(100), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    entry_date: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    created_by: Mapped[str] = mapped_column(String(80), default="admin")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


class InwardHeader(Base):
    __tablename__ = "inward_headers"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    inward_no: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    category: Mapped[str] = mapped_column(String(40), default="RAW_MATERIAL")
    vendor_name: Mapped[str] = mapped_column(String(160), nullable=False)
    inward_datetime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    invoice_no: Mapped[str] = mapped_column(String(80), default="")


class InwardLine(Base):
    __tablename__ = "inward_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    inward_no: Mapped[str] = mapped_column(ForeignKey("inward_headers.inward_no"), nullable=False)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), nullable=False)
    qty_kg: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    moisture: Mapped[str] = mapped_column(String(40), default="")
    voided: Mapped[bool] = mapped_column(Boolean, default=False)


class ProductionRun(Base):
    __tablename__ = "production_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    batch_no: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    run_datetime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    product_id: Mapped[int] = mapped_column(ForeignKey("items.id"), nullable=False)
    input_kg: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False)
    output_kg: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False)
    wastage_kg: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False)


class PackingRun(Base):
    __tablename__ = "packing_runs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pack_no: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    pack_datetime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    semi_item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), nullable=False)
    semi_lot: Mapped[str] = mapped_column(String(80), nullable=False)
    total_kg: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False)


class PackingLine(Base):
    __tablename__ = "packing_lines"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pack_no: Mapped[str] = mapped_column(String(40), nullable=False)
    pouch_item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), nullable=False)
    count: Mapped[int] = mapped_column(Integer, nullable=False)
    kg: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False)


class SalesDispatch(Base):
    __tablename__ = "sales_dispatches"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    dispatch_no: Mapped[str] = mapped_column(String(40), unique=True, nullable=False)
    dispatch_datetime: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    item_id: Mapped[int] = mapped_column(ForeignKey("items.id"), nullable=False)
    lot_no: Mapped[str] = mapped_column(String(80), nullable=False)
    qty: Mapped[Decimal] = mapped_column(Numeric(18, 3), nullable=False)
    rate: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)
    customer: Mapped[str] = mapped_column(String(160), default="")
    sale_ref: Mapped[str] = mapped_column(String(100), default="")
    voided: Mapped[bool] = mapped_column(Boolean, default=False)


class Expense(Base):
    __tablename__ = "expenses"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    expense_date: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False)
    description: Mapped[str] = mapped_column(String(200), default="")
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=0)


class AppUser(Base):
    __tablename__ = "app_users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(80), unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(160), default="")
    role: Mapped[str] = mapped_column(String(40), nullable=False)
    password_hash: Mapped[str] = mapped_column(String(300), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    details: Mapped[str] = mapped_column(Text, default="")
    username: Mapped[str] = mapped_column(String(80), default="admin")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())


def init_db():
    Base.metadata.create_all(engine)


def lot_balances(session, item_id):
    """Balance per lot for one item, oldest lot first. Only lots with stock left."""
    rows = session.execute(
        select(StockMovement.lot_no,
               func.sum(StockMovement.qty_in - StockMovement.qty_out).label("bal"))
        .where(StockMovement.item_id == item_id)
        .group_by(StockMovement.lot_no)
        .order_by(func.min(StockMovement.id))
    ).all()
    result = []
    for r in rows:
        bal = Decimal(str(r.bal or 0)).quantize(QTY_Q)
        if bal > 0:
            result.append((r.lot_no, bal))
    return result


def total_balance(session, item_id):
    return sum((bal for _, bal in lot_balances(session, item_id)), Decimal("0"))


def lot_costs(session, item_id):
    """Average cost per unit for each lot, from all its incoming movements."""
    rows = session.execute(
        select(StockMovement.lot_no,
               func.sum(StockMovement.qty_in * StockMovement.unit_cost),
               func.sum(StockMovement.qty_in))
        .where(StockMovement.item_id == item_id, StockMovement.qty_in > 0)
        .group_by(StockMovement.lot_no)
    ).all()
    out = {}
    for lot, value, qty in rows:
        q = Decimal(str(qty or 0))
        out[lot] = (Decimal(str(value or 0)) / q) if q else Decimal("0")
    return out


def item_avg_cost(session, item_id):
    """Average cost of everything currently in stock for one item."""
    costs = lot_costs(session, item_id)
    bals = lot_balances(session, item_id)
    qty = sum((b for _, b in bals), Decimal("0"))
    if qty == 0:
        return Decimal("0")
    value = sum((b * costs.get(lot, Decimal("0")) for lot, b in bals), Decimal("0"))
    return value / qty


def fifo_plan(session, item_id, qty):
    """Work out which lots a quantity would come from, oldest first, without changing anything.
    Returns (plan, shortfall). plan = list of (lot, take, unit_cost)."""
    need = Decimal(str(qty)).quantize(QTY_Q)
    plan = []
    if need <= 0:
        return plan, Decimal("0")
    costs = lot_costs(session, item_id)
    for lot, bal in lot_balances(session, item_id):
        if need <= 0:
            break
        take = min(bal, need)
        plan.append((lot, take, costs.get(lot, Decimal("0"))))
        need -= take
    return plan, max(need, Decimal("0"))


def add_audit(session, action, details, username="admin"):
    session.add(AuditLog(action=action, details=details, username=username))


def record_movement(session, item_id, movement_type, lot_no, qty_in=0, qty_out=0,
                    unit_cost=0, reference="", notes="", entry_date=None, username="admin"):
    qin = Decimal(str(qty_in or 0))
    qout = Decimal(str(qty_out or 0))
    if qin < 0 or qout < 0 or (qin > 0 and qout > 0):
        raise ValueError("Enter either a quantity in OR a quantity out.")
    if (qin > 0) == (qout > 0):
        raise ValueError("Exactly one of quantity in or quantity out must be greater than zero.")
    unit_cost_dec = Decimal(str(unit_cost or 0))
    if unit_cost_dec < 0:
        raise ValueError("Unit cost cannot be negative.")
    # Serialize stock issues for the same item on PostgreSQL. The row lock is held
    # until the surrounding transaction commits, preventing concurrent overselling.
    item_exists = session.execute(
        select(Item.id).where(Item.id == item_id).with_for_update()
    ).scalar_one_or_none()
    if item_exists is None:
        raise ValueError(f"Item {item_id} does not exist.")
    lot = (lot_no or "").strip() or "UNSPECIFIED"
    if qout > 0:
        balance = dict(lot_balances(session, item_id)).get(lot, Decimal("0"))
        if balance < qout:
            raise ValueError(f"Not enough stock in lot {lot}: need {qout}, available {balance}.")
    session.add(StockMovement(
        movement_type=movement_type, item_id=item_id, lot_no=lot,
        qty_in=qin, qty_out=qout, unit_cost=unit_cost_dec,
        reference=reference or "", notes=notes or "",
        entry_date=entry_date or datetime.now(), created_by=username,
    ))
    session.flush()


def consume_fifo(session, item_id, qty, movement_type, reference="", notes="", entry_date=None):
    """Take qty from an item, oldest lot first. Returns the total cost of what was taken."""
    need = Decimal(str(qty)).quantize(QTY_Q)
    if need <= 0:
        raise ValueError("Quantity must be greater than zero.")
    plan, short = fifo_plan(session, item_id, need)
    if short > 0:
        raise ValueError(f"Not enough stock: short by {short}.")
    total_cost = Decimal("0")
    for lot, take, cost in plan:
        record_movement(session, item_id, movement_type, lot, qty_out=take, unit_cost=cost,
                        reference=reference, notes=notes, entry_date=entry_date)
        total_cost += take * cost
    return total_cost


def stock_rows(session):
    stmt = (
        select(
            Item.id, Item.code, Item.name, Item.category, Item.base_unit,
            Item.reorder_level,
            func.coalesce(func.sum(StockMovement.qty_in - StockMovement.qty_out), 0).label("balance")
        )
        .outerjoin(StockMovement, StockMovement.item_id == Item.id)
        .where(Item.active == True)
        .group_by(Item.id)
        .order_by(Item.name)
    )
    return session.execute(stmt).all()
