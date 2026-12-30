"""Dummy (fictional) starter data for the CSD PoC, loaded by one click on the 'Demo data' screen.
Each set is one Studio requirement carrying seed_records operations. Every operation has a key_field, so loading again
skips what already exists. Company 'AI-Test' (abbreviation A) is the PoC company of the dev site."""
from __future__ import annotations
import datetime as dt
import json

CO, AB = "AI-Test", "A"
GROUPS = ["Liquor", "Groceries", "Electronics", "Household", "Personal Care", "Footwear", "Apparel"]
ITEMS = [("Basmati Rice 5kg", "Groceries"), ("Refined Oil 1L", "Groceries"), ("Tea 500g", "Groceries"), ("Sugar 1kg", "Groceries"),
         ("Wheat Flour 10kg", "Groceries"), ("Toor Dal 1kg", "Groceries"), ("Detergent Powder 1kg", "Household"),
         ("Bath Soap Pack of 4", "Personal Care"), ("Toothpaste 150g", "Personal Care"), ("Shampoo 340ml", "Personal Care"),
         ("LED TV 43in", "Electronics"), ("Refrigerator 260L", "Electronics"), ("Washing Machine 7kg", "Electronics"),
         ("Mixer Grinder 750W", "Electronics"), ("Microwave Oven 25L", "Electronics"), ("Whisky 750ml", "Liquor"),
         ("Rum 750ml", "Liquor"), ("Brandy 750ml", "Liquor"), ("Beer Case 12x650ml", "Liquor"), ("Vodka 750ml", "Liquor"),
         ("Formal Shoes", "Footwear"), ("Sports Shoes", "Footwear"), ("Uniform Shirt", "Apparel"), ("Track Suit", "Apparel"),
         ("Steel Utensil Set", "Household"), ("Pressure Cooker 5L", "Household"), ("Bedsheet Double", "Household"),
         ("Blanket Wool", "Household"), ("Water Bottle 1L", "Household"), ("Dry Fruits Box 1kg", "Groceries")]
DEPOTS = ["Delhi", "Mumbai", "Kolkata", "Chennai", "Pune", "Lucknow"]
SUPPLIERS = ["Alpha Foods Pvt Ltd", "Bharat Beverages Ltd", "Cosmo Electronics", "Delta Household Products", "Eastern Distillers",
             "Frontier Footwear", "Gemini Apparel", "Himalaya Personal Care", "Indus Appliances", "Jupiter Traders",
             "Kaveri Agro Foods", "Lotus Home Care"]
URCS = ["Grant Plastics Ltd.", "Northern Command URC", "Southern Command URC", "Eastern Command URC", "Western Command URC",
        "Central Command URC", "Navy Base URC Kochi", "Air Force Station URC Ambala", "Garrison URC Jodhpur", "Cantonment URC Pune"]


def _op(doctype: str, key: str, records: list[dict]) -> dict:
    return {"op": "seed_records", "doctype": doctype, "key_field": key, "update_existing": False, "records": records}


def _pos() -> list[dict]:
    out = []
    for k in range(1, 13):
        d = dt.date(2026, 1, 15) + dt.timedelta(days=25 * k)
        due = (d + dt.timedelta(days=14)).isoformat()
        out.append({"supplier": SUPPLIERS[k % 12], "company": CO, "transaction_date": d.isoformat(), "schedule_date": due,
                    "remarks": f"PoC dummy PO {k:02d}", "docstatus": 1,
                    "items": [{"item_code": f"CSD-{(k * 2 + j) % 30 + 1:03d}", "qty": 20 + 5 * j, "rate": 150 + 10 * j + k,
                               "schedule_date": due, "warehouse": f"Depot {DEPOTS[k % 6]} - {AB}"} for j in range(3)]})
    return out


def sets() -> list[dict]:
    """In loading order: later sets use records of earlier ones."""
    return [
        {"id": "item_groups", "title": "Item groups", "note": "7 groups of the canteen range",
         "ops": [_op("Item Group", "item_group_name", [{"item_group_name": g, "parent_item_group": "All Item Groups", "is_group": 0} for g in GROUPS])]},
        {"id": "items", "title": "Items", "note": "30 fictional canteen items",
         "ops": [_op("Item", "item_code", [{"item_code": f"CSD-{i:03d}", "item_name": n, "item_group": g, "stock_uom": "Nos", "is_stock_item": 1,
                                            "valuation_rate": 100 + i * 37, "standard_rate": 120 + i * 41} for i, (n, g) in enumerate(ITEMS, 1)])]},
        {"id": "warehouses", "title": "Depots (warehouses)", "note": "6 fictional depots",
         "ops": [_op("Warehouse", "warehouse_name", [{"warehouse_name": f"Depot {d}", "company": CO} for d in DEPOTS])]},
        {"id": "suppliers", "title": "Suppliers", "note": "12 fictional suppliers",
         "ops": [_op("Supplier", "supplier_name", [{"supplier_name": s, "supplier_group": "All Supplier Groups", "supplier_type": "Company", "country": "India"} for s in SUPPLIERS])]},
        {"id": "urcs", "title": "URC customers", "note": "10 fictional Unit Run Canteens",
         "ops": [_op("Customer", "customer_name", [{"customer_name": u, "customer_group": "All Customer Groups", "territory": "India", "customer_type": "Company"} for u in URCS])]},
        {"id": "purchase_orders", "title": "Purchase orders", "note": "12 submitted orders over the year, for supply chain, budget and three-way-match demos",
         "ops": [_op("Purchase Order", "remarks", _pos())]},
    ]


def text_for(s: dict) -> str:
    return (f"PoC dummy data: {s['title']} ({s['note']}). All records are fictional. "
            f"[[studio-ops]]{json.dumps(s['ops'], separators=(',', ':'))}[[/studio-ops]]")


def count(s: dict) -> int:
    return sum(len(o["records"]) for o in s["ops"])
