import hashlib
import hmac
import os
from datetime import datetime, date, time as dtime
from decimal import Decimal

import pandas as pd
import streamlit as st
from sqlalchemy import select, func, delete, update

from db import (
    init_db, SessionLocal, Item, BomLine, InwardHeader, InwardLine, ProductionRun,
    PackingRun, PackingLine, SalesDispatch, Expense, AppUser, StockMovement,
    record_movement, consume_fifo, fifo_plan, lot_balances, lot_costs, item_avg_cost,
    total_balance, add_audit as _db_add_audit, AuditLog,
)

APP_DIR = os.path.dirname(os.path.abspath(__file__))
LOGO_PATH = os.path.join(APP_DIR, "logo.png")

st.set_page_config(page_title="Stock & Production", page_icon="📦", layout="wide")

st.markdown("""
<style>
  .block-container { padding-top: 1.5rem; padding-bottom: 2.5rem; max-width: 1500px; }
  [data-testid="stSidebar"] { border-right: 1px solid rgba(128,128,128,.18); }
  [data-testid="stMetric"] { background: var(--secondary-background-color); padding: 14px 16px; border-radius: 12px; }
  div[data-testid="stDataFrame"] { border: 1px solid rgba(128,128,128,.18); border-radius: 10px; overflow: hidden; }
  div.stButton > button[kind="primary"], button[kind="primaryFormSubmit"] { border-radius: 9px; font-weight: 600; }
  div[data-testid="stForm"] { border: 1px solid rgba(128,128,128,.18); border-radius: 12px; padding: 1rem; }
  h1 { letter-spacing: -.03em; }

  @media (max-width: 768px) {
    .block-container { padding: 0.75rem 0.85rem 2.25rem 0.85rem !important; }
    [data-testid="stMetric"] { padding: 10px 12px !important; }
    [data-testid="stMetricValue"] { font-size: 1.25rem !important; }
    div.stButton > button, button[kind="primaryFormSubmit"] { min-height: 44px; }
    [data-baseweb="input"] > div, [data-baseweb="select"] > div { min-height: 44px; }
    h1 { font-size: 1.65rem !important; }
  }
</style>
""", unsafe_allow_html=True)

PAGES = ["Dashboard", "Material Inward", "Production", "Sale Dispatch", "Expenses", "Stock Reports", "Masters & Records"]
CATEGORIES = ["RAW_MATERIAL", "WHOLE_SPICE", "SEMI_FINISHED", "FINISHED_GOOD",
              "PACKAGING_MATERIAL", "BY_PRODUCT", "WASTE"]
RAW_CATEGORIES = ["RAW_MATERIAL", "WHOLE_SPICE"]
PRODUCTION_STAGES = ["Raw Material", "Semi-Finished", "Finished Goods"]
UNITS = ["kg", "g", "pcs", "pack", "litre"]
EXPENSE_CATEGORIES = ["Packaging cost", "Electricity bill", "Fuel & Diesel", "Utilities", "Misc", "Others"]
ROLES = ["Admin", "Owner", "Supervisor", "Storekeeper", "Dispatch"]
LEDGER_TYPES = ["All", "RM_INWARD", "PRODUCTION_CONSUME", "PRODUCTION_OUTPUT", "PACKING_CONSUME",
                "PACKING_OUTPUT", "SALES_DISPATCH", "RM_REVERSAL", "DISPATCH_REVERSAL"]
INWARD_COLS = ["Inward No", "Date & Time", "Category", "Vendor", "Invoice No",
               "Item", "Qty (kg)", "Amount (₹)", "Moisture", "Voided"]
LEDGER_COLS = ["Date", "Type", "Category", "Item Code", "Item", "Lot", "Qty In", "Qty Out",
               "Rate (₹)", "Amount (₹)", "Sale (₹)", "Reference", "Notes"]
DISPATCH_COLS = ["Dispatch No", "Date & Time", "Pouch", "Batch (lot)", "Qty (pcs)", "Rate (₹)",
                 "Amount (₹)", "Customer", "Sale order / DN", "Voided"]


# ---------------------------------------------------------
# HELPERS
# ---------------------------------------------------------
def to_dec(v):
    if v is None or pd.isna(v):
        return Decimal("0")
    return Decimal(str(v))


def fnum(v):
    return float(v or 0)


def df_from(rows, cols):
    data = [[float(v) if isinstance(v, Decimal) else v for v in r] for r in rows]
    return pd.DataFrame(data, columns=cols)


def load_table(query, cols):
    with SessionLocal() as s:
        return df_from(s.execute(query).all(), cols)


def flash(msg):
    st.session_state["banner"] = msg


def show_banner():
    if "banner" in st.session_state:
        st.success(st.session_state.pop("banner"))


def compact_toggle(key):
    return st.toggle("Compact mobile table view", value=True, key=key)


def show_table(df, compact_cols, key, empty_msg="No records yet."):
    if df is None or df.empty:
        st.caption(empty_msg)
        return
    if compact_toggle(key):
        cols = [c for c in compact_cols if c in df.columns]
        st.dataframe(df[cols], use_container_width=True, hide_index=True)
    else:
        st.dataframe(df, use_container_width=True, hide_index=True)


def next_no(session, model, prefix):
    count = session.scalar(select(func.count(model.id))) or 0
    return f"{prefix}-{datetime.now():%Y%m%d}-{count + 1:04d}"


def hash_password(pw):
    salt = os.urandom(16).hex()
    digest = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 100000).hex()
    return f"{salt}${digest}"


def add_audit(session, action, details, username=None):
    actor = username or st.session_state.get("sf_user", "system")
    _db_add_audit(session, action, details, actor)


def verify_password(password, stored_hash):
    try:
        salt, expected = stored_hash.split("$", 1)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 100000).hex()
        return hmac.compare_digest(actual, expected)
    except (ValueError, AttributeError):
        return False


LOGIN_CSS = """
<style>
.st-key-login_card {
    max-width: 440px; margin: 40px auto; background: #ffffff;
    padding: 32px 36px; border-radius: 14px;
    box-shadow: 0 10px 30px rgba(15, 23, 42, 0.10);
}
@media (max-width: 768px) {
    .st-key-login_card { margin: 16px auto; padding: 22px 18px; }
}
.st-key-login_card [data-testid="stImage"] { display: flex; justify-content: center; }
.sf-login-title { text-align: center; font-size: 1.7rem; font-weight: 700; color: #0f172a; margin-top: 6px; }
.sf-login-sub { text-align: center; color: #64748b; margin-bottom: 18px; }
.st-key-login_card button[kind="primary"] {
    background: #0f8a86; border-color: #0f8a86; width: 100%;
}
.st-key-login_card button[kind="primary"]:hover { background: #0c7470; border-color: #0c7470; }
</style>
"""


def login_logo_html(width=180):
    """Centered, slightly brighter copy of the logo. The file on disk is not changed."""
    import base64
    import io
    from PIL import Image, ImageEnhance
    img = Image.open(LOGO_PATH).convert("RGBA")
    alpha = img.split()[3]
    rgb = img.convert("RGB")
    rgb = ImageEnhance.Brightness(rgb).enhance(1.2)
    rgb = ImageEnhance.Contrast(rgb).enhance(1.1)
    out = rgb.convert("RGBA")
    out.putalpha(alpha)
    buf = io.BytesIO()
    out.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode()
    return (f'<img src="data:image/png;base64,{b64}" '
            f'style="display:block;margin:0 auto 8px auto;width:{width}px;max-width:100%;">')


def render_login():
    st.markdown(LOGIN_CSS, unsafe_allow_html=True)
    with st.container(key="login_card"):
        if os.path.exists(LOGO_PATH):
            st.markdown(login_logo_html(180), unsafe_allow_html=True)
        st.markdown('<div class="sf-login-title">Sign in</div>'
                    '<div class="sf-login-sub">Stock &amp; Production Management</div>',
                    unsafe_allow_html=True)

        with SessionLocal() as s:
            user_count = s.scalar(select(func.count(AppUser.id))) or 0
        if user_count == 0:
            st.info("First-time setup: create the initial administrator account.")
            with st.form("first_admin_setup"):
                username = st.text_input("Administrator username")
                full_name = st.text_input("Full name")
                password = st.text_input("Password", type="password")
                confirm = st.text_input("Confirm password", type="password")
                submitted = st.form_submit_button("Create administrator", type="primary")
            if submitted:
                if not username.strip() or len(password) < 10:
                    st.error("Enter a username and a password of at least 10 characters.")
                elif password != confirm:
                    st.error("Passwords do not match.")
                else:
                    try:
                        with SessionLocal.begin() as s:
                            if s.scalar(select(AppUser.id).where(AppUser.username == username.strip())):
                                raise ValueError("That username already exists.")
                            s.add(AppUser(username=username.strip(), full_name=full_name.strip(), role="Admin",
                                          password_hash=hash_password(password), active=True))
                            add_audit(s, "CREATE_FIRST_ADMIN", f"Initial administrator {username.strip()}",
                                      username.strip())
                        st.session_state["sf_user"] = username.strip()
                        st.session_state["sf_role"] = "Admin"
                        st.rerun()
                    except Exception as exc:
                        st.error(str(exc))
            return

        with st.form("login_form"):
            username = st.text_input("User ID")
            password = st.text_input("Password", type="password")
            submitted = st.form_submit_button("Sign in", type="primary")
        if submitted:
            with SessionLocal() as s:
                user = s.scalar(select(AppUser).where(AppUser.username == username.strip(),
                                                      AppUser.active == True))
                valid = bool(user and verify_password(password, user.password_hash))
                if valid:
                    st.session_state["sf_user"] = user.username
                    st.session_state["sf_role"] = user.role
                    st.rerun()
            st.error("Invalid user ID or password, or the account is inactive.")


def permitted_pages(role):
    if role in ("Admin", "Owner"):
        return PAGES
    if role == "Supervisor":
        return [p for p in PAGES if p != "Masters & Records"]
    if role == "Storekeeper":
        return ["Dashboard", "Material Inward", "Stock Reports"]
    if role == "Dispatch":
        return ["Dashboard", "Sale Dispatch", "Stock Reports"]
    return ["Dashboard"]


def get_items(category=None, only_pouches=False):
    with SessionLocal() as s:
        q = select(Item).where(Item.active == True)
        if category:
            q = q.where(Item.category == category)
        items = s.execute(q.order_by(Item.name)).scalars().all()
    if only_pouches:
        items = [i for i in items if fnum(i.pack_kg) > 0]
    return items


def load_ledger():
    with SessionLocal() as s:
        rows = s.execute(
            select(StockMovement, Item).join(Item, StockMovement.item_id == Item.id)
            .order_by(StockMovement.id)
        ).all()
        sales = dict(s.execute(select(SalesDispatch.dispatch_no, SalesDispatch.amount)).all())
    data = []
    for m, i in rows:
        qin, qout, rate = fnum(m.qty_in), fnum(m.qty_out), fnum(m.unit_cost)
        qty = qin or qout
        sale = fnum(sales.get(m.reference)) if m.movement_type == "SALES_DISPATCH" else 0.0
        data.append([m.entry_date, m.movement_type, i.category, i.code, i.name, m.lot_no,
                     qin, qout, rate, round(qty * rate, 2), sale, m.reference, m.notes])
    df = pd.DataFrame(data, columns=LEDGER_COLS)
    if not df.empty:
        df["Date"] = pd.to_datetime(df["Date"])
    return df


def qsum(df, name, types, col):
    if df.empty:
        return 0.0
    sub = df[(df["Item"] == name) & (df["Type"].isin(types))]
    return float(sub[col].sum())


def net(df, name):
    if df.empty:
        return 0.0
    sub = df[df["Item"] == name]
    return float(sub["Qty In"].sum() - sub["Qty Out"].sum())


def signed_value(df, name):
    if df.empty:
        return 0.0
    sub = df[df["Item"] == name]
    return float(((sub["Qty In"] - sub["Qty Out"]) * sub["Rate (₹)"]).sum())


def amt_of(df, typ, col="Amount (₹)"):
    if df.empty:
        return 0.0
    return float(df.loc[df["Type"] == typ, col].sum())


def period_picker(key):
    c1, c2 = st.columns(2)
    start = c1.date_input("From", value=date.today().replace(day=1), key=f"{key}_from")
    end = c2.date_input("To", value=date.today(), key=f"{key}_to")
    if start > end:
        st.error("'From' date must be before 'To' date.")
    return start, end


def in_period(df, start, end):
    if df.empty:
        return df
    d = df["Date"].dt.date
    return df[(d >= start) & (d <= end)]


# ---------------------------------------------------------
# PAGE 1: RAW MATERIAL INWARD (Mobile-First Line Builder)
# ---------------------------------------------------------
def render_inward():
    cat = st.selectbox("Category", CATEGORIES, key="inw_cat")
    items = get_items(category=cat)
    if not items:
        st.info(f"No items under {cat}. Add them in Masters & Records > Item master.")
    else:
        with SessionLocal() as s:
            preview = next_no(s, InwardHeader, "INW")
        st.caption(f"Inward No: **{preview}**")

        c1, c2 = st.columns(2)
        vendor = c1.text_input("Vendor name *", key="inw_vendor")
        invoice = c2.text_input("Invoice No", key="inw_invoice")
        c3, c4 = st.columns(2)
        inward_date = c3.date_input("Date", value=date.today(), key="inw_date")
        inward_time = c4.time_input(
            "Time", value=datetime.now().time().replace(second=0, microsecond=0), key="inw_time"
        )

        name_to_id = {i.name: i.id for i in items}
        names = list(name_to_id.keys())
        st.session_state.setdefault("inw_draft", [])

        st.markdown("**Add item line**")
        item_pick = st.selectbox("Item", names, key="inw_item_pick")
        q1, q2, q3 = st.columns(3)
        qty_in = q1.number_input("Qty (kg)", min_value=0.0, step=0.5, format="%.3f", key="inw_qty_in")
        rate_in = q2.number_input("Rate (₹/kg)", min_value=0.0, step=1.0, format="%.2f", key="inw_rate_in")
        moist_in = q3.text_input("Moisture", key="inw_moist_in")

        a1, a2 = st.columns(2)
        if a1.button("Add item line", use_container_width=True, key="inw_add_line"):
            if qty_in <= 0:
                st.error("Enter a quantity above zero.")
            else:
                st.session_state["inw_draft"].append({
                    "Item": item_pick,
                    "Qty (kg)": float(qty_in),
                    "Purchase rate (₹/kg)": float(rate_in),
                    "Moisture": moist_in.strip(),
                })
                st.rerun()

        if st.session_state["inw_draft"] and a2.button("Clear lines", use_container_width=True, key="inw_clear_lines"):
            st.session_state["inw_draft"] = []
            st.rerun()

        draft_df = pd.DataFrame(st.session_state["inw_draft"])
        if not draft_df.empty:
            draft_df["Purchase amount (₹)"] = (
                draft_df["Qty (kg)"] * draft_df["Purchase rate (₹/kg)"]
            ).round(2)
            st.caption("Queued items (purchase amount calculated automatically):")
            st.dataframe(
                draft_df[["Item", "Qty (kg)", "Purchase rate (₹/kg)", "Purchase amount (₹)"]],
                use_container_width=True, hide_index=True
            )
            rm_idx = st.selectbox(
                "Remove a line (optional)",
                options=[None] + list(range(len(draft_df))),
                format_func=lambda idx: "— Keep all lines —" if idx is None else (
                    f"Remove #{idx + 1}: {draft_df.iloc[idx]['Item']} ({draft_df.iloc[idx]['Qty (kg)']} kg)"
                ),
                key="inw_rm_idx",
            )
            if rm_idx is not None and st.button("Remove selected line", use_container_width=True, key="inw_rm_btn"):
                st.session_state["inw_draft"].pop(rm_idx)
                st.rerun()

            st.metric("Total inward amount", f"₹{draft_df['Purchase amount (₹)'].sum():,.2f}")

        if st.button("Save inward", type="primary", use_container_width=True, key="inw_save"):
            valid = draft_df[draft_df["Qty (kg)"].apply(lambda v: to_dec(v) > 0)] if not draft_df.empty else draft_df
            if not vendor.strip():
                st.error("Vendor name is required.")
            elif valid.empty:
                st.error("Add at least one item with quantity above zero.")
            else:
                when = datetime.combine(inward_date, inward_time)
                ok = False
                try:
                    with SessionLocal.begin() as s:
                        inward_no = next_no(s, InwardHeader, "INW")
                        s.add(InwardHeader(
                            inward_no=inward_no, category=cat, vendor_name=vendor.strip(),
                            inward_datetime=when, invoice_no=invoice.strip()
                        ))
                        s.flush()
                        for _, row in valid.iterrows():
                            item_id = name_to_id[row["Item"]]
                            qty = to_dec(row["Qty (kg)"])
                            purchase_rate = to_dec(row["Purchase rate (₹/kg)"])
                            amount = (qty * purchase_rate).quantize(Decimal("0.01"))
                            moisture = str(row.get("Moisture") or "")
                            s.add(InwardLine(
                                inward_no=inward_no, item_id=item_id, qty_kg=qty,
                                amount=amount, moisture=moisture
                            ))
                            s.flush()
                            record_movement(
                                s, item_id, "RM_INWARD", inward_no, qty_in=qty,
                                unit_cost=amount / qty, reference=invoice.strip(),
                                notes=f"Vendor: {vendor.strip()}. Moisture: {moisture}",
                                entry_date=when
                            )
                        add_audit(s, "INWARD", f"{inward_no} ({cat}) from {vendor.strip()}")
                    ok = True
                except Exception as e:
                    st.error(str(e))
                if ok:
                    st.session_state["inw_draft"] = []
                    flash(f"Inward {inward_no} saved and stock updated.")
                    st.rerun()

    st.divider()
    st.markdown("**Recent inward entries**")
    rows = load_table(
        select(InwardHeader.inward_no, InwardHeader.inward_datetime, InwardHeader.category,
               InwardHeader.vendor_name, InwardHeader.invoice_no, Item.name, InwardLine.qty_kg,
               InwardLine.amount, InwardLine.moisture, InwardLine.voided)
        .join(InwardLine, InwardLine.inward_no == InwardHeader.inward_no)
        .join(Item, Item.id == InwardLine.item_id)
        .order_by(InwardHeader.id.desc(), InwardLine.id).limit(300),
        INWARD_COLS
    )
    show_table(rows, ["Inward No", "Item", "Qty (kg)", "Amount (₹)"], "inw_hist_compact", "No inward entries yet.")


# ---------------------------------------------------------
# PRODUCTION: RAW MATERIAL VIEW
# ---------------------------------------------------------
def render_raw_view(item):
    with SessionLocal() as s:
        bals = lot_balances(s, item.id)
        costs = lot_costs(s, item.id)
        used_in = s.execute(
            select(Item.name, BomLine.pct).join(Item, Item.id == BomLine.product_id)
            .where(BomLine.ingredient_id == item.id).order_by(Item.name)
        ).all()
    total = float(sum((b for _, b in bals), Decimal("0")))
    m1, m2 = st.columns(2)
    m1.metric("Stock on hand (kg)", f"{total:,.3f}")
    avg = (sum((b * costs.get(lot, Decimal("0")) for lot, b in bals), Decimal("0")) / sum(
        (b for _, b in bals), Decimal("1"))) if bals else Decimal("0")
    m2.metric("Average cost (₹/kg)", f"₹{float(avg):,.2f}")
    if bals:
        lot_df = pd.DataFrame([{
            "Lot": lot, "Balance (kg)": float(b), "Cost per kg (₹)": round(float(costs.get(lot, 0)), 2),
            "Value (₹)": round(float(b * costs.get(lot, Decimal("0"))), 2),
        } for lot, b in bals])
        show_table(lot_df, ["Lot", "Balance (kg)", "Value (₹)"], f"raw_lots_{item.id}")
    else:
        st.info("No stock. Record it in Material Inward.")
    if used_in:
        st.caption("Used in: " + ", ".join(f"{n} ({fnum(p):g}%)" for n, p in used_in))


# ---------------------------------------------------------
# PRODUCTION: GRINDING (BOM)
# ---------------------------------------------------------
def grinding_plan(product_id, input_kg):
    """For each BOM ingredient: need, stock, shortfall, and the lot-by-lot plan."""
    out = []
    with SessionLocal() as s:
        bom = s.execute(
            select(BomLine, Item).join(Item, BomLine.ingredient_id == Item.id)
            .where(BomLine.product_id == product_id).order_by(Item.name)
        ).all()
        for b, i in bom:
            need = Decimal(str(round(input_kg * fnum(b.pct) / 100, 3)))
            plan, short = fifo_plan(s, i.id, need)
            out.append({
                "id": i.id, "name": i.name, "pct": fnum(b.pct),
                "need": float(need), "have": float(total_balance(s, i.id)),
                "short": float(short),
                "plan": [(lot, float(take), float(cost)) for lot, take, cost in plan],
                "avg": float(item_avg_cost(s, i.id)),
            })
    return out


def render_grinding(product):
    c1, c2 = st.columns(2)
    input_kg = c1.number_input("Total raw input (kg)", min_value=0.0, step=1.0, format="%.3f", key="gr_in")
    output_kg = c2.number_input("Ground output (kg)", min_value=0.0, step=0.5, format="%.3f", key="gr_out")

    ingredients = grinding_plan(product.id, input_kg)
    if not ingredients:
        st.warning("No BOM set for this product. Set it in Masters & Records > BOM.")
        return

    wastage = round(input_kg - output_kg, 3)
    wastage_pct = round(wastage / input_kg * 100, 2) if input_kg > 0 else 0.0
    if output_kg > input_kg:
        st.error("Output cannot be more than raw input.")
    elif wastage_pct > 4.0:
        st.warning(f"High wastage: {wastage} kg ({wastage_pct}%). Standard limit is 4.0%.")
    elif input_kg > 0:
        st.success(f"Wastage: {wastage} kg ({wastage_pct}%)")

    short_any = any(ing["short"] > 0 for ing in ingredients)
    est_cost = 0.0
    summary = []
    plan_rows = []
    for ing in ingredients:
        ing_cost = sum(take * cost for _, take, cost in ing["plan"])
        est_cost += ing_cost
        summary.append({
            "Ingredient": ing["name"], "BOM %": ing["pct"], "Required (kg)": ing["need"],
            "In stock (kg)": round(ing["have"], 3),
            "Status": "OK" if ing["short"] == 0 else f"SHORT by {ing['short']:.3f} kg",
            "Cost (₹)": round(ing_cost, 2),
        })
        for lot, take, cost in ing["plan"]:
            plan_rows.append({
                "Ingredient": ing["name"], "From lot": lot, "Take (kg)": round(take, 3),
                "Cost per kg (₹)": round(cost, 2), "Value (₹)": round(take * cost, 2),
            })

    st.markdown("**Raw material needed (from BOM)**")
    show_table(
        pd.DataFrame(summary),
        ["Ingredient", "Required (kg)", "In stock (kg)", "Status"],
        f"gr_bom_{product.id}",
    )

    with st.expander("Deduction plan: lots to be used (oldest first)", expanded=False):
        if plan_rows:
            st.dataframe(pd.DataFrame(plan_rows), use_container_width=True, hide_index=True)
        else:
            st.caption("Enter the input weight to see the plan.")

    m1, m2 = st.columns(2)
    m1.metric("Input cost (₹)", f"₹{est_cost:,.2f}")
    m2.metric("Cost per kg of output (₹)", f"₹{(est_cost / output_kg if output_kg else 0):,.2f}")

    if st.button("Post grinding batch", type="primary", use_container_width=True, key="gr_post"):
        problem = None
        if input_kg <= 0 or output_kg <= 0:
            problem = "Enter input and output weights."
        elif output_kg > input_kg:
            problem = "Output cannot be more than raw input."
        elif short_any:
            problem = "Some raw material is short. See the table above."
        if problem:
            st.error(problem)
        else:
            ok = False
            try:
                with SessionLocal.begin() as s:
                    batch = next_no(s, ProductionRun, "PRD")
                    now = datetime.now()
                    total_cost = Decimal("0")
                    for ing in ingredients:
                        need = Decimal(str(ing["need"]))
                        if need > 0:
                            total_cost += consume_fifo(s, ing["id"], need, "PRODUCTION_CONSUME",
                                                       reference=batch, notes=f"Used for {product.name}",
                                                       entry_date=now)
                    out_cost = total_cost / to_dec(output_kg)
                    record_movement(s, product.id, "PRODUCTION_OUTPUT", batch, qty_in=to_dec(output_kg),
                                    unit_cost=out_cost, reference=batch,
                                    notes=f"Input {input_kg} kg, wastage {wastage} kg", entry_date=now)
                    s.add(ProductionRun(batch_no=batch, run_datetime=now, product_id=product.id,
                                        input_kg=to_dec(input_kg), output_kg=to_dec(output_kg),
                                        wastage_kg=to_dec(wastage)))
                    add_audit(s, "PRODUCTION", f"{batch}: {product.name} in {input_kg} out {output_kg}")
                ok = True
            except Exception as e:
                st.error(str(e))
            if ok:
                flash(f"Batch {batch} posted. Wastage {wastage} kg ({wastage_pct}%).")
                st.rerun()


# ---------------------------------------------------------
# PRODUCTION: PACKING (Mobile-Friendly Line Builder)
# ---------------------------------------------------------
def render_packing(semi):
    with SessionLocal() as s:
        lots = lot_balances(s, semi.id)
        costs = lot_costs(s, semi.id)
        pouches = [p for p in s.execute(
            select(Item).where(Item.active == True, Item.parent_id == semi.id).order_by(Item.name)
        ).scalars().all() if fnum(p.pack_kg) > 0]

    if not lots:
        st.info("No stock of this product yet. Post a grinding batch first.")
        return
    if not pouches:
        st.warning("No pouch items for this product. In Masters & Records > Item master, add pouches "
                   "with Parent set to this product and Pack kg set.")
        return

    lot_map = {f"{lot}  (balance {float(b):,.3f} kg)": (lot, b) for lot, b in lots}
    pick = st.selectbox("Batch (lot)", list(lot_map.keys()), key=f"pk_lot_{semi.id}")
    semi_lot, lot_bal = lot_map[pick]
    lot_cost_kg = costs.get(semi_lot, Decimal("0"))

    pouch_by_name = {p.name: p for p in pouches}
    draft_key = f"pk_draft_{semi.id}_{semi_lot}"
    st.session_state.setdefault(draft_key, [])

    p1, p2 = st.columns([2, 1])
    pouch_pick = p1.selectbox("Pouch", list(pouch_by_name.keys()), key=f"pk_pouch_{semi.id}")
    count_in = p2.number_input("Count", min_value=0, step=1, key=f"pk_cnt_{semi.id}")

    b1, b2 = st.columns(2)
    if b1.button("Add pouch line", use_container_width=True, key=f"pk_add_{semi.id}"):
        if int(count_in) <= 0:
            st.error("Enter a pouch count above zero.")
        else:
            st.session_state[draft_key].append({"Pouch": pouch_pick, "Count": int(count_in)})
            st.rerun()
    if st.session_state[draft_key] and b2.button("Clear lines", use_container_width=True, key=f"pk_clr_{semi.id}"):
        st.session_state[draft_key] = []
        st.rerun()

    valid = pd.DataFrame(st.session_state[draft_key])
    if not valid.empty:
        valid = valid.groupby("Pouch", as_index=False)["Count"].sum()
        valid["Powder (kg)"] = [
            round(float(Decimal(int(r["Count"])) * to_dec(pouch_by_name[r["Pouch"]].pack_kg)), 3)
            for _, r in valid.iterrows()
        ]
        st.dataframe(valid, use_container_width=True, hide_index=True)

    kg_used = Decimal("0")
    if not valid.empty:
        for _, r in valid.iterrows():
            kg_used += Decimal(int(to_dec(r["Count"]))) * to_dec(pouch_by_name[r["Pouch"]].pack_kg)
    kg_used = kg_used.quantize(Decimal("0.001"))
    cost_used = (kg_used * lot_cost_kg).quantize(Decimal("0.01"))

    m1, m2 = st.columns(2)
    m1.metric("Powder to use (kg)", f"{float(kg_used):,.3f}")
    m2.metric("Available in batch (kg)", f"{float(lot_bal):,.3f}")
    st.metric("Powder cost moving to pouches (₹)", f"₹{float(cost_used):,.2f}")
    st.caption(f"Deducted from lot **{semi_lot}** at ₹{float(lot_cost_kg):,.2f} per kg.")
    if kg_used > lot_bal:
        st.error("Not enough powder in this batch.")

    if st.button("Post packing", type="primary", use_container_width=True, key=f"pk_post_{semi.id}"):
        if valid.empty:
            st.error("Add at least one pouch line.")
        elif kg_used > lot_bal:
            st.error("Not enough powder in this batch.")
        else:
            ok = False
            try:
                with SessionLocal.begin() as s:
                    pack_no = next_no(s, PackingRun, "PKG")
                    now = datetime.now()
                    record_movement(s, semi.id, "PACKING_CONSUME", semi_lot, qty_out=kg_used,
                                    unit_cost=lot_cost_kg, reference=pack_no,
                                    notes="Powder packed", entry_date=now)
                    s.add(PackingRun(pack_no=pack_no, pack_datetime=now, semi_item_id=semi.id,
                                     semi_lot=semi_lot, total_kg=kg_used))
                    s.flush()
                    for _, r in valid.iterrows():
                        p = pouch_by_name[r["Pouch"]]
                        count = int(to_dec(r["Count"]))
                        kg = (Decimal(count) * to_dec(p.pack_kg)).quantize(Decimal("0.001"))
                        s.add(PackingLine(pack_no=pack_no, pouch_item_id=p.id, count=count, kg=kg))
                        record_movement(s, p.id, "PACKING_OUTPUT", semi_lot, qty_in=Decimal(count),
                                        unit_cost=lot_cost_kg * to_dec(p.pack_kg),
                                        reference=pack_no,
                                        notes=f"Packed from {semi.name}, batch {semi_lot}", entry_date=now)
                    add_audit(s, "PACKING", f"{pack_no}: {kg_used} kg from {semi_lot}")
                ok = True
            except Exception as e:
                st.error(str(e))
            if ok:
                st.session_state[draft_key] = []
                flash(f"Packing {pack_no} posted. {float(kg_used):,.3f} kg packed.")
                st.rerun()


# ---------------------------------------------------------
# PRODUCTION STAGE 1: RAW MATERIAL
# ---------------------------------------------------------
def render_raw_stage():
    raws = [i for i in get_items() if i.category in RAW_CATEGORIES]
    st.markdown("### 1. Raw material stock")
    if not raws:
        st.info("No raw material items yet. Add them in Masters & Records > Item master.")
    else:
        item = st.selectbox("Raw material", raws, format_func=lambda i: i.name, key="pr_raw")
        render_raw_view(item)

    st.divider()
    st.markdown("### 2. Grinding batch (BOM)")
    semis = get_items(category="SEMI_FINISHED")
    if not semis:
        st.info("Add a Semi-Finished item in Masters & Records > Item master, then set its BOM.")
        return
    product = st.selectbox("Product being ground", semis, format_func=lambda i: i.name, key="gr_product")
    render_grinding(product)

    st.divider()
    st.markdown("### 3. Packing (pouches)")
    st.caption(f"Pack the ground {product.name} from a batch.")
    render_packing(product)


# ---------------------------------------------------------
# PRODUCTION STAGE 2: SEMI-FINISHED (packing only)
# ---------------------------------------------------------
def render_semi_stage():
    semis = get_items(category="SEMI_FINISHED")
    if not semis:
        st.info("No semi-finished items yet. Add them in Masters & Records > Item master.")
        return
    semi = st.selectbox("Semi-finished product", semis, format_func=lambda i: i.name, key="pk_semi")
    st.markdown("### Packing (pouches)")
    render_packing(semi)


# ---------------------------------------------------------
# PRODUCTION STAGE 3: FINISHED GOODS (stock view)
# ---------------------------------------------------------
def render_finished_stage():
    pouches = get_items(category="FINISHED_GOOD")
    if not pouches:
        st.info("No finished goods yet. Add pouch items in Masters & Records > Item master.")
        return
    item = st.selectbox("Finished good", pouches, format_func=lambda i: i.name, key="pk_fg")
    with SessionLocal() as s:
        bals = lot_balances(s, item.id)
        costs = lot_costs(s, item.id)
    total = float(sum((b for _, b in bals), Decimal("0")))
    st.metric("Pouches in stock (pcs)", f"{total:,.0f}")
    if bals:
        fg_df = pd.DataFrame([{
            "Batch (lot)": lot, "Balance (pcs)": float(b),
            "Cost per pouch (₹)": round(float(costs.get(lot, 0)), 2),
            "Value (₹)": round(float(b * costs.get(lot, Decimal("0"))), 2),
        } for lot, b in bals])
        show_table(fg_df, ["Batch (lot)", "Balance (pcs)", "Value (₹)"], f"fg_lots_{item.id}")
    else:
        st.info("No stock of this pouch. Pack a batch first.")


# ---------------------------------------------------------
# PRODUCTION HISTORY
# ---------------------------------------------------------
def render_production_history():
    ledger = load_ledger()

    st.markdown("**Grinding batches**")
    with SessionLocal() as s:
        runs = s.execute(
            select(ProductionRun, Item).join(Item, Item.id == ProductionRun.product_id)
            .order_by(ProductionRun.id.desc()).limit(200)
        ).all()
    if runs:
        rows = []
        for r, it in runs:
            if ledger.empty:
                input_cost = out_cost = 0.0
            else:
                input_cost = float(ledger.loc[(ledger["Type"] == "PRODUCTION_CONSUME") &
                                              (ledger["Reference"] == r.batch_no), "Amount (₹)"].sum())
                out_cost = float(ledger.loc[(ledger["Type"] == "PRODUCTION_OUTPUT") &
                                            (ledger["Reference"] == r.batch_no), "Amount (₹)"].sum())
            out_kg = fnum(r.output_kg)
            rows.append({
                "Batch No": r.batch_no, "Date & Time": r.run_datetime, "Product": it.name,
                "Input (kg)": fnum(r.input_kg), "Output (kg)": out_kg,
                "Wastage (kg)": fnum(r.wastage_kg),
                "Wastage %": round(fnum(r.wastage_kg) / fnum(r.input_kg) * 100, 2) if fnum(r.input_kg) else 0,
                "Input cost (₹)": round(input_cost, 2),
                "Cost per kg (₹)": round(out_cost / out_kg, 2) if out_kg else 0,
            })
        show_table(
            pd.DataFrame(rows),
            ["Batch No", "Product", "Output (kg)", "Wastage %"],
            "pr_hist_grind_compact",
            "No grinding batches yet.",
        )
    else:
        st.caption("No grinding batches yet.")

    st.markdown("**Packing**")
    packs = load_table(
        select(PackingLine.pack_no, PackingRun.pack_datetime, PackingRun.semi_lot,
               Item.name, PackingLine.count, PackingLine.kg)
        .join(PackingRun, PackingRun.pack_no == PackingLine.pack_no)
        .join(Item, Item.id == PackingLine.pouch_item_id)
        .order_by(PackingLine.id.desc()).limit(200),
        ["Pack No", "Date & Time", "From Batch", "Pouch", "Count", "Powder (kg)"])
    if packs.empty:
        st.caption("No packing yet.")
    else:
        if not ledger.empty:
            costs = []
            for _, p in packs.iterrows():
                c = ledger.loc[(ledger["Type"] == "PACKING_OUTPUT") & (ledger["Reference"] == p["Pack No"]) &
                               (ledger["Item"] == p["Pouch"]), "Amount (₹)"].sum()
                costs.append(round(float(c), 2))
            packs["Pouch cost (₹)"] = costs
        else:
            packs["Pouch cost (₹)"] = 0.0
        show_table(
            packs,
            ["Pack No", "Pouch", "Count", "Powder (kg)"],
            "pr_hist_pack_compact",
            "No packing yet.",
        )


def render_production():
    stage = st.selectbox("Stage", PRODUCTION_STAGES, key="pr_stage")
    if stage == "Raw Material":
        render_raw_stage()
    elif stage == "Semi-Finished":
        render_semi_stage()
    else:
        render_finished_stage()

    st.divider()
    render_production_history()


# ---------------------------------------------------------
# PAGE 3: SALE DISPATCH (+ OTHER EXPENSES)
# ---------------------------------------------------------
def render_dispatch_form():
    pouches = get_items(only_pouches=True)
    if not pouches:
        st.info("No pouch items yet. Add them in Masters & Records > Item master (set Pack kg and Parent).")
        return
    pouch = st.selectbox("Pouch item", pouches, format_func=lambda i: i.name, key="ds_item")
    with SessionLocal() as s:
        lots = lot_balances(s, pouch.id)
        costs = lot_costs(s, pouch.id)
    if not lots:
        st.info("No stock of this pouch. Pack a batch first.")
        return

    lot_map = {f"{lot}  (balance {float(b):,.0f} pcs)": (lot, b) for lot, b in lots}
    lot_pick = st.selectbox("Batch (lot)", list(lot_map.keys()), key="ds_lot")
    lot_no, lot_bal = lot_map[lot_pick]
    unit_cost = costs.get(lot_no, Decimal("0"))

    disp_date = st.date_input("Date", value=date.today(), key="ds_date")
    c2, c3 = st.columns(2)
    qty = c2.number_input("Qty (pcs)", min_value=0, step=1, key="ds_qty")
    rate = c3.number_input("Sale rate per pouch (₹)", min_value=0.0, step=1.0, format="%.2f", key="ds_rate")
    c4, c5 = st.columns(2)
    customer = c4.text_input("Customer", key="ds_cust")
    sale_ref = c5.text_input("Sale order / delivery note", key="ds_ref")

    sale_amount = round(int(qty) * rate, 2)
    cost_value = round(int(qty) * float(unit_cost), 2)
    m1, m2 = st.columns(2)
    m1.metric("Selling amount", f"₹{sale_amount:,.2f}")
    m2.metric("Stock cost", f"₹{cost_value:,.2f}")
    st.caption(f"Cost per pouch from batch {lot_no}: ₹{float(unit_cost):,.2f}. "
               f"Available: {float(lot_bal):,.0f} pcs.")

    if st.button("Record dispatch", type="primary", use_container_width=True, key="ds_save"):
        if int(qty) <= 0:
            st.error("Enter a quantity above zero.")
        elif int(qty) > float(lot_bal):
            st.error("Not enough pouches in this batch.")
        else:
            ok = False
            try:
                with SessionLocal.begin() as s:
                    dno = next_no(s, SalesDispatch, "DSP")
                    when = datetime.combine(disp_date, datetime.now().time().replace(microsecond=0))
                    cost_now = lot_costs(s, pouch.id).get(lot_no, Decimal("0"))
                    record_movement(s, pouch.id, "SALES_DISPATCH", lot_no, qty_out=Decimal(int(qty)),
                                    unit_cost=cost_now, reference=dno,
                                    notes=f"{customer.strip()} | {sale_ref.strip()}", entry_date=when)
                    s.add(SalesDispatch(dispatch_no=dno, dispatch_datetime=when, item_id=pouch.id,
                                        lot_no=lot_no, qty=Decimal(int(qty)), rate=to_dec(rate),
                                        amount=to_dec(sale_amount), customer=customer.strip(),
                                        sale_ref=sale_ref.strip()))
                    add_audit(s, "DISPATCH", f"{dno}: {pouch.name} x {int(qty)} to {customer.strip()}")
                ok = True
            except Exception as e:
                st.error(str(e))
            if ok:
                flash(f"Dispatch {dno} recorded: {int(qty)} x {pouch.name}, sale ₹{sale_amount:,.2f}.")
                st.rerun()


def render_expenses_form():
    with st.form("expense_form", clear_on_submit=True):
        e1, e2 = st.columns(2)
        exp_date = e1.date_input("Date", value=date.today())
        exp_cat = e2.selectbox("Category", EXPENSE_CATEGORIES)
        desc = st.text_input("Description")
        amt = st.number_input("Amount (₹)", min_value=0.0, step=10.0, format="%.2f")
        save_exp = st.form_submit_button("Save expense", use_container_width=True)
    if save_exp:
        if amt <= 0:
            st.error("Amount must be greater than zero.")
        else:
            with SessionLocal.begin() as s:
                s.add(Expense(expense_date=datetime.combine(exp_date, dtime(0, 0)),
                              category=exp_cat, description=desc.strip(), amount=to_dec(amt)))
                add_audit(s, "EXPENSE", f"{exp_cat}: {desc.strip()} ₹{amt}")
            flash(f"Expense saved: {exp_cat} ₹{amt:,.2f}.")
            st.rerun()


def render_dispatch():
    st.subheader("Sale dispatch")
    render_dispatch_form()
    st.divider()
    st.markdown("**Recent dispatches**")
    disp = load_table(
        select(SalesDispatch.dispatch_no, SalesDispatch.dispatch_datetime, Item.name, SalesDispatch.lot_no,
               SalesDispatch.qty, SalesDispatch.rate, SalesDispatch.amount, SalesDispatch.customer,
               SalesDispatch.sale_ref, SalesDispatch.voided)
        .join(Item, Item.id == SalesDispatch.item_id)
        .order_by(SalesDispatch.id.desc()).limit(300),
        DISPATCH_COLS)
    show_table(
        disp,
        ["Dispatch No", "Pouch", "Qty (pcs)", "Amount (₹)"],
        "ds_hist_compact",
        "No dispatches yet.",
    )


def render_expenses():
    st.subheader("Operating expenses")
    st.caption("Record factory and operating costs here. This is an expense register, not a full accounting ledger.")
    render_expenses_form()
    st.divider()
    st.markdown("**Expense history**")
    exp_df = load_table(
        select(Expense.expense_date, Expense.category, Expense.description, Expense.amount)
        .order_by(Expense.expense_date.desc()).limit(500),
        ["Date", "Category", "Description", "Amount (₹)"])
    if exp_df.empty:
        st.info("No expenses recorded yet.")
    else:
        exp_df["Date"] = pd.to_datetime(exp_df["Date"])
        total = float(exp_df["Amount (₹)"].sum())
        st.metric("Expenses recorded (latest 500 entries)", f"₹{total:,.2f}")
        c1, c2 = st.columns(2)
        c1.download_button("Download expenses CSV", exp_df.to_csv(index=False).encode("utf-8-sig"),
                           "expenses.csv", "text/csv", use_container_width=True)
        c2.caption("Use Masters & Records → Edit expenses to correct an entry.")
        show_table(exp_df, ["Date", "Category", "Amount (₹)"], "exp_hist_compact")


# ---------------------------------------------------------
# PAGE 4: STOCK LEDGER
# ---------------------------------------------------------
def render_ledger():
    st.subheader("Stock ledger: inward to dispatch")
    ledger = load_ledger()
    start, end = period_picker("lg")
    c1, c2, c3 = st.columns(3)
    cat_opts = ["All"] + (sorted(ledger["Category"].unique().tolist()) if not ledger.empty else [])
    cat_pick = c1.selectbox("Category", cat_opts, key="lg_cat")
    typ = c2.selectbox("Type", LEDGER_TYPES, key="lg_type")
    item_names = ["All"] + (sorted(ledger["Item"].unique().tolist()) if not ledger.empty else [])
    item_pick = c3.selectbox("Item", item_names, key="lg_item")

    if ledger.empty:
        st.info("No stock movements yet.")
        return

    view = in_period(ledger, start, end)
    if cat_pick != "All":
        view = view[view["Category"] == cat_pick]
    if typ != "All":
        view = view[view["Type"] == typ]
    if item_pick != "All":
        view = view[view["Item"] == item_pick]

    m1, m2 = st.columns(2)
    m1.metric("Inward value (₹)", f"₹{amt_of(view, 'RM_INWARD'):,.2f}")
    m2.metric("Sales value (₹)", f"₹{amt_of(view, 'SALES_DISPATCH', 'Sale (₹)'):,.2f}")
    st.metric("Dispatch cost (₹)", f"₹{amt_of(view, 'SALES_DISPATCH'):,.2f}")

    show_table(view, ["Date", "Type", "Item", "Qty In", "Qty Out", "Amount (₹)"], "lg_table_compact")
    st.download_button("Download ledger CSV", view.to_csv(index=False).encode("utf-8-sig"),
                       "stock_ledger.csv", "text/csv", use_container_width=True)


# ---------------------------------------------------------
# PAGE 5: DASHBOARD
# ---------------------------------------------------------
def render_dashboard():
    start, end = period_picker("db")
    if start > end:
        return

    ledger = load_ledger()
    if ledger.empty:
        before = during = upto = ledger
    else:
        d = ledger["Date"].dt.date
        before = ledger[d < start]
        during = ledger[(d >= start) & (d <= end)]
        upto = ledger[d <= end]

    rows = []
    for it in get_items():
        reorder = fnum(it.reorder_level)
        closing = net(upto, it.name)
        rows.append({
            "Code": it.code, "Item": it.name, "Category": it.category, "Unit": it.base_unit,
            "Opening": round(net(before, it.name), 3),
            "Inward": round(qsum(during, it.name, ["RM_INWARD"], "Qty In"), 3),
            "Produced": round(qsum(during, it.name, ["PRODUCTION_OUTPUT", "PACKING_OUTPUT"], "Qty In"), 3),
            "Used": round(qsum(during, it.name, ["PRODUCTION_CONSUME", "PACKING_CONSUME"], "Qty Out"), 3),
            "Dispatched": round(qsum(during, it.name, ["SALES_DISPATCH"], "Qty Out"), 3),
            "Reversed": round(qsum(during, it.name, ["RM_REVERSAL", "DISPATCH_REVERSAL"], "Qty In")
                              - qsum(during, it.name, ["RM_REVERSAL", "DISPATCH_REVERSAL"], "Qty Out"), 3),
            "Closing": round(closing, 3),
            "Closing value (₹)": round(signed_value(upto, it.name), 2),
            "Status": "LOW" if closing <= reorder else "OK",
        })
    stock_df = pd.DataFrame(rows)

    raw_kg = 0.0
    if not stock_df.empty:
        raw_kg = float(stock_df.loc[stock_df["Category"].isin(RAW_CATEGORIES), "Closing"].sum())

    inward_value = amt_of(during, "RM_INWARD") - amt_of(during, "RM_REVERSAL")
    grinding_cost = amt_of(during, "PRODUCTION_CONSUME")
    sales_value = amt_of(during, "SALES_DISPATCH", "Sale (₹)")
    cogs = amt_of(during, "SALES_DISPATCH")

    exp_df = load_table(select(Expense.expense_date, Expense.category, Expense.description, Expense.amount),
                        ["Date", "Category", "Description", "Amount (₹)"])
    if not exp_df.empty:
        exp_df["Date"] = pd.to_datetime(exp_df["Date"])
        exp_df = exp_df[(exp_df["Date"].dt.date >= start) & (exp_df["Date"].dt.date <= end)]
    expense_total = float(exp_df["Amount (₹)"].sum()) if not exp_df.empty else 0.0

    runs = load_table(select(ProductionRun.batch_no, ProductionRun.run_datetime, ProductionRun.input_kg,
                             ProductionRun.output_kg, ProductionRun.wastage_kg),
                      ["Batch No", "Date & Time", "Input (kg)", "Output (kg)", "Wastage (kg)"])
    if not runs.empty:
        runs["Date & Time"] = pd.to_datetime(runs["Date & Time"])
        runs = runs[(runs["Date & Time"].dt.date >= start) & (runs["Date & Time"].dt.date <= end)]
    wastage_total = float(runs["Wastage (kg)"].sum()) if not runs.empty else 0.0

    stock_value = float(stock_df["Closing value (₹)"].sum()) if not stock_df.empty else 0.0

    r1a, r1b = st.columns(2)
    r1a.metric("Raw material in stock (kg)", f"{raw_kg:,.1f}")
    r1b.metric("Current stock value", f"₹{stock_value:,.2f}")

    r2a, r2b = st.columns(2)
    r2a.metric("Wastage in period (kg)", f"{wastage_total:,.1f}")
    r2b.metric("Batches in period", len(runs))

    r3a, r3b = st.columns(2)
    r3a.metric("Raw material bought (net)", f"₹{inward_value:,.2f}")
    r3b.metric("Raw material used in grinding", f"₹{grinding_cost:,.2f}")

    r4a, r4b = st.columns(2)
    r4a.metric("Other expenses", f"₹{expense_total:,.2f}")
    r4b.metric("Sales value", f"₹{sales_value:,.2f}")

    st.metric("Cost of dispatched stock", f"₹{cogs:,.2f}")

    st.divider()
    st.markdown("**Stock flow: opening to closing**")
    if stock_df.empty:
        st.info("No items yet.")
    else:
        show_table(
            stock_df,
            ["Item", "Opening", "Inward", "Closing", "Status"],
            "db_stock_compact",
            "No items yet.",
        )

    st.divider()
    st.markdown("**All records in period**")
    with st.expander("Raw material inward"):
        inw = load_table(
            select(InwardHeader.inward_no, InwardHeader.inward_datetime, InwardHeader.category,
                   InwardHeader.vendor_name, InwardHeader.invoice_no, Item.name, InwardLine.qty_kg,
                   InwardLine.amount, InwardLine.moisture, InwardLine.voided)
            .join(InwardLine, InwardLine.inward_no == InwardHeader.inward_no)
            .join(Item, Item.id == InwardLine.item_id).order_by(InwardHeader.id.desc()),
            INWARD_COLS)
        if not inw.empty:
            inw["Date & Time"] = pd.to_datetime(inw["Date & Time"])
            inw = inw[(inw["Date & Time"].dt.date >= start) & (inw["Date & Time"].dt.date <= end)]
        st.dataframe(inw, use_container_width=True, hide_index=True)

    with st.expander("Grinding batches"):
        st.dataframe(runs, use_container_width=True, hide_index=True)

    with st.expander("Packing"):
        packs = load_table(
            select(PackingLine.pack_no, PackingRun.pack_datetime, PackingRun.semi_lot, Item.name,
                   PackingLine.count, PackingLine.kg)
            .join(PackingRun, PackingRun.pack_no == PackingLine.pack_no)
            .join(Item, Item.id == PackingLine.pouch_item_id).order_by(PackingLine.id.desc()),
            ["Pack No", "Date & Time", "From Batch", "Pouch", "Count", "Powder (kg)"])
        if not packs.empty:
            packs["Date & Time"] = pd.to_datetime(packs["Date & Time"])
            packs = packs[(packs["Date & Time"].dt.date >= start) & (packs["Date & Time"].dt.date <= end)]
        st.dataframe(packs, use_container_width=True, hide_index=True)

    with st.expander("Sales dispatch"):
        disp = load_table(
            select(SalesDispatch.dispatch_no, SalesDispatch.dispatch_datetime, Item.name, SalesDispatch.lot_no,
                   SalesDispatch.qty, SalesDispatch.rate, SalesDispatch.amount, SalesDispatch.customer,
                   SalesDispatch.sale_ref, SalesDispatch.voided)
            .join(Item, Item.id == SalesDispatch.item_id).order_by(SalesDispatch.id.desc()),
            DISPATCH_COLS)
        if not disp.empty:
            disp["Date & Time"] = pd.to_datetime(disp["Date & Time"])
            disp = disp[(disp["Date & Time"].dt.date >= start) & (disp["Date & Time"].dt.date <= end)]
        st.dataframe(disp, use_container_width=True, hide_index=True)

    with st.expander("Operating expenses"):
        st.dataframe(exp_df, use_container_width=True, hide_index=True)

    with st.expander("Full stock ledger"):
        st.dataframe(in_period(ledger, start, end), use_container_width=True, hide_index=True)


# ---------------------------------------------------------
# PAGE 6: EDIT RECORDS
# ---------------------------------------------------------
def render_items_master():
    with SessionLocal() as s:
        all_items = s.execute(select(Item).order_by(Item.name)).scalars().all()
    semis = [i for i in all_items if i.category == "SEMI_FINISHED"]
    parent_opts = [None] + semis

    def pname(x):
        return "— none —" if x is None else x.name

    st.markdown("**Add item**")
    with st.form("new_item_form", clear_on_submit=True):
        a, b, c = st.columns(3)
        code = a.text_input("Item code *")
        name = b.text_input("Item name *")
        cat = c.selectbox("Category", CATEGORIES)
        d, e, f = st.columns(3)
        unit = d.selectbox("Base unit", UNITS)
        reorder = e.number_input("Reorder level", min_value=0.0, step=1.0, format="%.3f")
        pack = f.number_input("Pack size (kg per pouch)", min_value=0.0, step=0.05, format="%.3f")
        parent = st.selectbox("Parent semi-finished (for pouches)", parent_opts, format_func=pname)
        save_new = st.form_submit_button("Save item", use_container_width=True)

    if save_new:
        if not code.strip() or not name.strip():
            st.error("Item code and name are required.")
        else:
            ok = False
            try:
                with SessionLocal.begin() as s:
                    if s.scalar(select(Item).where(Item.code == code.strip().upper())):
                        raise ValueError("Item code already exists.")
                    s.add(Item(code=code.strip().upper(), name=name.strip(), category=cat,
                               base_unit=unit, reorder_level=to_dec(reorder), pack_kg=to_dec(pack),
                               parent_id=parent.id if parent else None))
                    add_audit(s, "CREATE_ITEM", f"{code.strip().upper()} - {name.strip()}")
                ok = True
            except Exception as e:
                st.error(str(e))
            if ok:
                flash(f"Item {name.strip()} saved.")
                st.rerun()

    st.divider()
    st.markdown("**Edit item**")
    if all_items:
        target = st.selectbox("Item", all_items, format_func=lambda i: f"{i.code} — {i.name}", key="em_pick")
        cur_parent = next((k for k, p in enumerate(parent_opts) if p is not None and p.id == target.parent_id), 0)
        with st.form(f"edit_item_{target.id}"):
            e1, e2 = st.columns(2)
            ename = e1.text_input("Name", value=target.name)
            ecat = e2.selectbox("Category", CATEGORIES,
                                index=CATEGORIES.index(target.category) if target.category in CATEGORIES else 0)
            e3, e4, e5 = st.columns(3)
            ereorder = e3.number_input("Reorder level", min_value=0.0, value=fnum(target.reorder_level),
                                       step=1.0, format="%.3f")
            epack = e4.number_input("Pack size (kg per pouch)", min_value=0.0, value=fnum(target.pack_kg),
                                    step=0.05, format="%.3f")
            eact = e5.checkbox("Active", value=bool(target.active))
            eparent = st.selectbox("Parent semi-finished", parent_opts, index=cur_parent, format_func=pname)
            save_edit = st.form_submit_button("Update item", use_container_width=True)
        if save_edit:
            if not ename.strip():
                st.error("Name cannot be empty.")
            else:
                with SessionLocal.begin() as s:
                    obj = s.get(Item, target.id)
                    obj.name = ename.strip()
                    obj.category = ecat
                    obj.reorder_level = to_dec(ereorder)
                    obj.pack_kg = to_dec(epack)
                    obj.active = eact
                    obj.parent_id = eparent.id if eparent else None
                    add_audit(s, "UPDATE_ITEM", f"{obj.code}: {obj.name}")
                flash(f"Item {ename.strip()} updated.")
                st.rerun()

    items_df = pd.DataFrame([{
        "Code": i.code, "Name": i.name, "Category": i.category, "Unit": i.base_unit,
        "Reorder": fnum(i.reorder_level), "Pack kg": fnum(i.pack_kg),
        "Parent": next((p.name for p in all_items if p.id == i.parent_id), ""),
        "Active": i.active,
    } for i in all_items])
    if not items_df.empty:
        st.dataframe(items_df, use_container_width=True, hide_index=True)


def render_bom():
    st.markdown("Set the ingredients for each semi-finished product. Percentages must add up to 100%.")
    semis = get_items(category="SEMI_FINISHED")
    raws = [i for i in get_items() if i.category in RAW_CATEGORIES]
    if not semis or not raws:
        st.info("Add Semi-Finished and Raw Material items first.")
        return

    prod = st.selectbox("Semi-finished product", semis, format_func=lambda i: i.name, key="bom_prod")
    with SessionLocal() as s:
        existing = s.execute(
            select(BomLine, Item).join(Item, Item.id == BomLine.ingredient_id)
            .where(BomLine.product_id == prod.id)
        ).all()
    start_rows = [{"Ingredient": i.name, "Percent": fnum(b.pct)} for b, i in existing]
    if not start_rows:
        start_rows = [{"Ingredient": raws[0].name, "Percent": 100.0}]

    edited = st.data_editor(
        pd.DataFrame(start_rows), num_rows="dynamic", hide_index=True, use_container_width=True,
        key=f"bom_{prod.id}",
        column_config={
            "Ingredient": st.column_config.SelectboxColumn("Ingredient", options=[r.name for r in raws],
                                                           required=True),
            "Percent": st.column_config.NumberColumn("Percent (%)", min_value=0.0, max_value=100.0,
                                                     format="%.3f"),
        },
    )
    rows = edited.dropna(subset=["Ingredient"])
    rows = rows[rows["Percent"].apply(lambda v: to_dec(v) > 0)]
    total = round(float(rows["Percent"].apply(to_dec).sum()), 3) if not rows.empty else 0.0
    st.caption(f"Total: **{total}%** (must be exactly 100%)")

    if st.button("Save BOM", type="primary", use_container_width=True, key="bom_save"):
        name_to_raw = {r.name: r.id for r in raws}
        if abs(total - 100) > 0.001:
            st.error("BOM percentages must add up to 100%.")
        elif rows["Ingredient"].duplicated().any():
            st.error("The same ingredient appears twice. Combine those rows.")
        else:
            ok = False
            try:
                with SessionLocal.begin() as s:
                    s.execute(delete(BomLine).where(BomLine.product_id == prod.id))
                    for _, r in rows.iterrows():
                        s.add(BomLine(product_id=prod.id, ingredient_id=name_to_raw[r["Ingredient"]],
                                      pct=to_dec(r["Percent"])))
                    add_audit(s, "BOM_SAVE", f"{prod.name}: {len(rows)} ingredients")
                ok = True
            except Exception as e:
                st.error(str(e))
            if ok:
                flash(f"BOM saved for {prod.name}.")
                st.rerun()


def render_edit_inward():
    with SessionLocal() as s:
        heads = s.execute(select(InwardHeader).order_by(InwardHeader.id.desc())).scalars().all()
    if not heads:
        st.info("No inward entries yet.")
        return

    h = st.selectbox("Inward entry", heads, format_func=lambda x: f"{x.inward_no} — {x.vendor_name}",
                     key="ei_pick")
    with st.form(f"edit_inward_{h.id}"):
        v = st.text_input("Vendor name", value=h.vendor_name)
        inv = st.text_input("Invoice No", value=h.invoice_no or "")
        d = st.date_input("Date", value=h.inward_datetime.date())
        t = st.time_input("Time", value=h.inward_datetime.time())
        save_h = st.form_submit_button("Update header", use_container_width=True)
    if save_h:
        if not v.strip():
            st.error("Vendor name is required.")
        else:
            with SessionLocal.begin() as s:
                obj = s.get(InwardHeader, h.id)
                obj.vendor_name = v.strip()
                obj.invoice_no = inv.strip()
                obj.inward_datetime = datetime.combine(d, t)
                s.execute(update(StockMovement).where(
                    StockMovement.lot_no == obj.inward_no,
                    StockMovement.movement_type == "RM_INWARD"
                ).values(entry_date=obj.inward_datetime))
                add_audit(s, "EDIT_INWARD", f"{obj.inward_no} header updated")
            flash(f"Inward {h.inward_no} updated.")
            st.rerun()

    with SessionLocal() as s:
        lines = s.execute(
            select(InwardLine, Item).join(Item, Item.id == InwardLine.item_id)
            .where(InwardLine.inward_no == h.inward_no).order_by(InwardLine.id)
        ).all()
    st.markdown("**Lines**")
    st.dataframe(pd.DataFrame([{
        "Item": i.name, "Qty (kg)": fnum(l.qty_kg), "Amount (₹)": fnum(l.amount),
        "Moisture": l.moisture, "Voided": l.voided,
    } for l, i in lines]), use_container_width=True, hide_index=True)

    live = [(l.id, i.name, fnum(l.qty_kg)) for l, i in lines if not l.voided]
    if live:
        st.caption("To correct a quantity: void the wrong line (stock is reversed), then enter a new inward.")
        pick_line = st.selectbox("Line to void", live, format_func=lambda x: f"{x[1]} — {x[2]} kg",
                                 key="ei_line")
        if st.button("Void line and reverse stock", use_container_width=True, key="ei_void"):
            ok = False
            try:
                with SessionLocal.begin() as s:
                    line = s.get(InwardLine, pick_line[0])
                    original_rate = (to_dec(line.amount) / to_dec(line.qty_kg)) if to_dec(line.qty_kg) else Decimal("0")
                    record_movement(s, line.item_id, "RM_REVERSAL", h.inward_no, qty_out=line.qty_kg,
                                    unit_cost=original_rate, reference=h.inward_no,
                                    notes="Voided inward line", entry_date=datetime.now())
                    line.voided = True
                    add_audit(s, "VOID_INWARD_LINE", f"{h.inward_no}: {pick_line[1]} {pick_line[2]} kg")
                ok = True
            except Exception as e:
                st.error(str(e))
            if ok:
                flash(f"Line voided. Stock reversed for {pick_line[1]}.")
                st.rerun()


def render_edit_dispatch():
    with SessionLocal() as s:
        rows = s.execute(
            select(SalesDispatch, Item).join(Item, Item.id == SalesDispatch.item_id)
            .order_by(SalesDispatch.id.desc())
        ).all()
    if not rows:
        st.info("No dispatches yet.")
        return

    pick = st.selectbox("Dispatch", rows,
                        format_func=lambda r: f"{r[0].dispatch_no} — {r[1].name} x {int(fnum(r[0].qty))}"
                                              + (" (voided)" if r[0].voided else ""),
                        key="ed_pick")
    d, it = pick
    with st.form(f"edit_dispatch_{d.id}"):
        cust = st.text_input("Customer", value=d.customer or "")
        sref = st.text_input("Sale order / delivery note", value=d.sale_ref or "")
        new_rate = st.number_input("Sale rate per pouch (₹)", min_value=0.0, value=fnum(d.rate),
                                   step=1.0, format="%.2f")
        save_d = st.form_submit_button("Update dispatch", use_container_width=True)
    if save_d:
        with SessionLocal.begin() as s:
            obj = s.get(SalesDispatch, d.id)
            obj.customer = cust.strip()
            obj.sale_ref = sref.strip()
            obj.rate = to_dec(new_rate)
            obj.amount = to_dec(round(fnum(obj.qty) * new_rate, 2))
            s.execute(update(StockMovement).where(
                StockMovement.reference == d.dispatch_no,
                StockMovement.movement_type == "SALES_DISPATCH"
            ).values(notes=f"{cust.strip()} | {sref.strip()}"))
            add_audit(s, "EDIT_DISPATCH", f"{d.dispatch_no} customer/rate updated")
        flash(f"Dispatch {d.dispatch_no} updated.")
        st.rerun()

    if d.voided:
        st.info("This dispatch is already voided.")
    elif st.button("Void dispatch and return stock", use_container_width=True, key="ed_void"):
        ok = False
        try:
            with SessionLocal.begin() as s:
                orig_cost = s.execute(
                    select(StockMovement.unit_cost).where(
                        StockMovement.reference == d.dispatch_no,
                        StockMovement.movement_type == "SALES_DISPATCH")
                ).scalars().first()
                record_movement(s, d.item_id, "DISPATCH_REVERSAL", d.lot_no, qty_in=to_dec(d.qty),
                                unit_cost=orig_cost or 0, reference=d.dispatch_no,
                                notes="Voided dispatch", entry_date=datetime.now())
                obj = s.get(SalesDispatch, d.id)
                obj.voided = True
                add_audit(s, "VOID_DISPATCH", f"{d.dispatch_no} voided")
            ok = True
        except Exception as e:
            st.error(str(e))
        if ok:
            flash(f"Dispatch {d.dispatch_no} voided and stock returned.")
            st.rerun()


def render_edit_expenses():
    with SessionLocal() as s:
        exps = s.execute(select(Expense).order_by(Expense.id.desc())).scalars().all()
    if not exps:
        st.info("No expenses to edit yet.")
        return
    target_exp = st.selectbox(
        "Expense", exps,
        format_func=lambda x: f"#{x.id} {x.expense_date:%d-%m-%Y} {x.category} ₹{fnum(x.amount):,.2f}",
        key="exp_pick")
    with st.form(f"edit_exp_{target_exp.id}"):
        d1, d2 = st.columns(2)
        ed = d1.date_input("Date", value=target_exp.expense_date.date())
        cat_i = EXPENSE_CATEGORIES.index(target_exp.category) if target_exp.category in EXPENSE_CATEGORIES else 0
        ec = d2.selectbox("Category", EXPENSE_CATEGORIES, index=cat_i)
        edesc = st.text_input("Description", value=target_exp.description or "")
        eamt = st.number_input("Amount (₹)", min_value=0.0, value=fnum(target_exp.amount), step=10.0, format="%.2f")
        save_e = st.form_submit_button("Update expense", use_container_width=True)
    if save_e:
        with SessionLocal.begin() as s:
            obj = s.get(Expense, target_exp.id)
            obj.expense_date = datetime.combine(ed, dtime(0, 0))
            obj.category = ec
            obj.description = edesc.strip()
            obj.amount = to_dec(eamt)
            add_audit(s, "UPDATE_EXPENSE", f"Expense #{obj.id}: {ec} ₹{eamt}")
        flash(f"Expense #{target_exp.id} updated.")
        st.rerun()


def render_users():
    st.markdown("**Create user**")
    with st.form("new_user_form", clear_on_submit=True):
        u1, u2 = st.columns(2)
        username = u1.text_input("Username *")
        full_name = u2.text_input("Full name")
        u3, u4 = st.columns(2)
        role = u3.selectbox("Role", ROLES)
        pw = u4.text_input("Password *", type="password")
        make_user = st.form_submit_button("Create user", use_container_width=True)
    if make_user:
        if not username.strip() or len(pw) < 10:
            st.error("Username is required and password must be at least 10 characters.")
        else:
            ok = False
            try:
                with SessionLocal.begin() as s:
                    if s.scalar(select(AppUser).where(AppUser.username == username.strip())):
                        raise ValueError("Username already exists.")
                    s.add(AppUser(username=username.strip(), full_name=full_name.strip(), role=role,
                                  password_hash=hash_password(pw)))
                    add_audit(s, "CREATE_USER", f"{username.strip()} as {role}")
                ok = True
            except Exception as e:
                st.error(str(e))
            if ok:
                flash(f"User {username.strip()} created as {role}.")
                st.rerun()

    with SessionLocal() as s:
        users = s.execute(select(AppUser).order_by(AppUser.username)).scalars().all()
    if users:
        st.markdown("**Enable or disable a user**")
        pick_user = st.selectbox("User", users, format_func=lambda u: f"{u.username} ({u.role})", key="user_pick")
        new_status = st.checkbox("Active", value=bool(pick_user.active), key="user_active")
        if st.button("Update user status", use_container_width=True, key="user_save"):
            with SessionLocal.begin() as s:
                obj = s.get(AppUser, pick_user.id)
                obj.active = new_status
                add_audit(s, "UPDATE_USER", f"{obj.username} active={new_status}")
            flash(f"User {pick_user.username} updated.")
            st.rerun()
        st.dataframe(pd.DataFrame([{
            "Username": u.username, "Full name": u.full_name, "Role": u.role, "Active": u.active
        } for u in users]), use_container_width=True, hide_index=True)
    st.caption("User passwords are stored as salted PBKDF2 hashes. Access is controlled by role.")


def render_audit_history():
    with SessionLocal() as s:
        rows = s.execute(select(AuditLog).order_by(AuditLog.id.desc()).limit(500)).scalars().all()
    if not rows:
        st.info("No audit history yet.")
        return
    data = [{"Date & Time": r.created_at, "User": r.username, "Action": r.action, "Details": r.details}
            for r in rows]
    st.dataframe(pd.DataFrame(data), use_container_width=True, hide_index=True)


def render_edit():
    st.caption("Stock is never edited in place. Mistakes are fixed by voiding, which reverses the stock "
               "and keeps the history.")
    sections = {
        "Item master": render_items_master,
        "BOM": render_bom,
        "Edit inward": render_edit_inward,
        "Edit dispatch": render_edit_dispatch,
        "Edit expenses": render_edit_expenses,
        "Users": render_users,
        "Audit history": render_audit_history,
    }
    section = st.selectbox("Section", list(sections.keys()), key="mr_section")
    st.divider()
    sections[section]()


# ---------------------------------------------------------
# SIDEBAR AND ROUTING
# ---------------------------------------------------------
init_db()

if not st.session_state.get("sf_user"):
    render_login()
    st.stop()

current_role = st.session_state.get("sf_role", "")
allowed_pages = permitted_pages(current_role)

with st.sidebar:
    st.markdown(
        """
        <style>
        .sf-tagline { text-align: center; color: #6b7280; font-size: 0.95rem; margin-top: 0.25rem; }
        </style>
        """,
        unsafe_allow_html=True,
    )
    if os.path.exists(LOGO_PATH):
        st.image(LOGO_PATH, use_container_width=True)
    st.markdown('<div class="sf-tagline">STOCK &amp; PRODUCTION</div>', unsafe_allow_html=True)
    st.divider()
    st.caption(f"Signed in: **{st.session_state.get('sf_user')}** · {current_role}")
    if st.button("Sign out", use_container_width=True):
        st.session_state.pop("sf_user", None)
        st.session_state.pop("sf_role", None)
        st.rerun()
    page = st.radio("Main menu", allowed_pages, label_visibility="collapsed")

st.title(page)
st.caption("Stock & Production Management")
show_banner()

if page == "Dashboard":
    render_dashboard()
elif page == "Material Inward":
    render_inward()
elif page == "Production":
    render_production()
elif page == "Sale Dispatch":
    render_dispatch()
elif page == "Expenses":
    render_expenses()
elif page == "Stock Reports":
    render_ledger()
elif page == "Masters & Records":
    render_edit()
