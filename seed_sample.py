import os
import shutil
from datetime import datetime, timedelta
from decimal import Decimal

from db import (engine, init_db, SessionLocal, Item, BomLine, InwardHeader, InwardLine,
                ProductionRun, PackingRun, PackingLine, SalesDispatch, Expense,
                record_movement, consume_fifo, lot_costs)

DB_FILE = "spiceflow.db"
D = Decimal
Q3 = D("0.001")
Q2 = D("0.01")


def at(days_ago, hour=9):
    return (datetime.now() - timedelta(days=days_ago)).replace(hour=hour, minute=0, second=0, microsecond=0)


def reset_database():
    if os.path.exists(DB_FILE):
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        shutil.copy2(DB_FILE, f"spiceflow_backup_{stamp}.db")
        print(f"Backup saved as spiceflow_backup_{stamp}.db")
    engine.dispose()
    if os.path.exists(DB_FILE):
        os.remove(DB_FILE)
    init_db()
    print("Database cleared and recreated")


def make_items(s):
    def mk(code, name, cat, unit="kg", reorder=0, pack=0, parent=None):
        it = Item(code=code, name=name, category=cat, base_unit=unit,
                  reorder_level=D(str(reorder)), pack_kg=D(str(pack)),
                  parent_id=parent.id if parent else None)
        s.add(it)
        s.flush()
        return it

    it = {}
    it["RGI"] = mk("RAW-RGI", "Ragi", "RAW_MATERIAL", reorder=200)
    it["RCE"] = mk("RAW-RCE", "Rice", "RAW_MATERIAL", reorder=100)
    it["CHL"] = mk("RAW-CHL", "Byadagi Chilli", "RAW_MATERIAL", reorder=150)
    it["RGF"] = mk("SEMI-RGF", "Ragi Flour", "SEMI_FINISHED")
    it["CHF"] = mk("SEMI-CHF", "Chilli Powder", "SEMI_FINISHED")
    it["RGF100"] = mk("PCH-RGF-100", "Ragi Flour 100g", "FINISHED_GOOD", "pcs", 20, 0.1, it["RGF"])
    it["RGF500"] = mk("PCH-RGF-500", "Ragi Flour 500g", "FINISHED_GOOD", "pcs", 20, 0.5, it["RGF"])
    it["CHF200"] = mk("PCH-CHF-200", "Chilli Powder 200g", "FINISHED_GOOD", "pcs", 20, 0.2, it["CHF"])

    s.add_all([
        BomLine(product_id=it["RGF"].id, ingredient_id=it["RGI"].id, pct=D("80")),
        BomLine(product_id=it["RGF"].id, ingredient_id=it["RCE"].id, pct=D("20")),
        BomLine(product_id=it["CHF"].id, ingredient_id=it["CHL"].id, pct=D("100")),
    ])
    s.flush()
    return it


def inward(s, no, vendor, invoice, when, lines):
    s.add(InwardHeader(inward_no=no, category="RAW_MATERIAL", vendor_name=vendor,
                       inward_datetime=when, invoice_no=invoice))
    s.flush()
    for item, qty, amount in lines:
        qty, amount = D(str(qty)), D(str(amount))
        s.add(InwardLine(inward_no=no, item_id=item.id, qty_kg=qty, amount=amount, moisture="OK"))
        s.flush()
        record_movement(s, item.id, "RM_INWARD", no, qty_in=qty, unit_cost=amount / qty,
                        reference=invoice, notes=f"Vendor: {vendor}. Moisture: OK", entry_date=when)


def grind(s, batch, product, bom, input_kg, output_kg, when):
    total = D("0")
    for ingredient, pct in bom:
        need = (D(str(input_kg)) * D(str(pct)) / 100).quantize(Q3)
        total += consume_fifo(s, ingredient.id, need, "PRODUCTION_CONSUME",
                              reference=batch, notes=f"Used for {product.name}", entry_date=when)
    out_kg = D(str(output_kg))
    in_kg = D(str(input_kg))
    record_movement(s, product.id, "PRODUCTION_OUTPUT", batch, qty_in=out_kg,
                    unit_cost=total / out_kg, reference=batch,
                    notes=f"Input {input_kg} kg, wastage {in_kg - out_kg} kg", entry_date=when)
    s.add(ProductionRun(batch_no=batch, run_datetime=when, product_id=product.id,
                        input_kg=in_kg, output_kg=out_kg, wastage_kg=in_kg - out_kg))
    s.flush()


def pack(s, pack_no, semi, semi_lot, counts, when):
    cost_kg = lot_costs(s, semi.id).get(semi_lot, D("0"))
    total_kg = sum((D(c) * D(str(p.pack_kg)) for p, c in counts), D("0")).quantize(Q3)
    record_movement(s, semi.id, "PACKING_CONSUME", semi_lot, qty_out=total_kg,
                    unit_cost=cost_kg, reference=pack_no, notes="Powder packed", entry_date=when)
    s.add(PackingRun(pack_no=pack_no, pack_datetime=when, semi_item_id=semi.id,
                     semi_lot=semi_lot, total_kg=total_kg))
    s.flush()
    for pouch, count in counts:
        kg = (D(count) * D(str(pouch.pack_kg))).quantize(Q3)
        s.add(PackingLine(pack_no=pack_no, pouch_item_id=pouch.id, count=count, kg=kg))
        record_movement(s, pouch.id, "PACKING_OUTPUT", semi_lot, qty_in=D(count),
                        unit_cost=cost_kg * D(str(pouch.pack_kg)), reference=pack_no,
                        notes=f"Packed from {semi.name}, batch {semi_lot}", entry_date=when)
    s.flush()


def dispatch(s, dno, pouch, lot, qty, rate, customer, sale_ref, when):
    cost = lot_costs(s, pouch.id).get(lot, D("0"))
    record_movement(s, pouch.id, "SALES_DISPATCH", lot, qty_out=D(qty), unit_cost=cost,
                    reference=dno, notes=f"{customer} | {sale_ref}", entry_date=when)
    amount = (D(qty) * D(str(rate))).quantize(Q2)
    s.add(SalesDispatch(dispatch_no=dno, dispatch_datetime=when, item_id=pouch.id, lot_no=lot,
                        qty=D(qty), rate=D(str(rate)), amount=amount,
                        customer=customer, sale_ref=sale_ref))
    s.flush()


def main():
    reset_database()
    with SessionLocal.begin() as s:
        it = make_items(s)

        inward(s, "INW-SAMPLE-01", "Guntur Spice Traders", "INV-101", at(4),
               [(it["RGI"], 1000, 40000), (it["RCE"], 300, 12000), (it["CHL"], 500, 150000)])
        inward(s, "INW-SAMPLE-02", "Guntur Spice Traders", "INV-118", at(2, 10),
               [(it["CHL"], 300, 99000)])

        grind(s, "PRD-SAMPLE-01", it["RGF"], [(it["RGI"], 80), (it["RCE"], 20)], 500, 480, at(3, 14))
        pack(s, "PKG-SAMPLE-01", it["RGF"], "PRD-SAMPLE-01",
             [(it["RGF100"], 100), (it["RGF500"], 100)], at(3, 17))

        grind(s, "PRD-SAMPLE-02", it["CHF"], [(it["CHL"], 100)], 300, 288, at(2, 15))
        pack(s, "PKG-SAMPLE-02", it["CHF"], "PRD-SAMPLE-02", [(it["CHF200"], 150)], at(2, 17))

        dispatch(s, "DSP-SAMPLE-01", it["RGF500"], "PRD-SAMPLE-01", 10, 120,
                 "Sample Customer A", "SO-001", at(1, 11))

        for days, cat, desc, amt in [
            (5, "Packaging cost", "Pouches 100g and 500g", 3500),
            (4, "Electricity bill", "Grinding machine", 8000),
            (3, "Fuel & Diesel", "Vehicle diesel", 4500),
        ]:
            s.add(Expense(expense_date=at(days, 0), category=cat, description=desc,
                          amount=D(str(amt))))

    print("Sample data loaded. Start the app now.")


if __name__ == "__main__":
    main()
