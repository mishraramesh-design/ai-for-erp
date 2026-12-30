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


# The site already holds five demo suppliers, each with a submitted Bank Guarantee, which a CSD purchase order requires.
BG = {"DEMO Supplier Alpha Pvt Ltd": "ACC-BG-2026-00001", "DEMO Supplier Beta Foods Ltd": "ACC-BG-2026-00002",
      "DEMO Supplier Gamma Beverages Pvt Ltd": "ACC-BG-2026-00003", "DEMO Supplier Delta Spices Ltd": "ACC-BG-2026-00004",
      "DEMO Supplier Epsilon Dairy Co": "ACC-BG-2026-00005"}


def _pos() -> list[dict]:
    out, names = [], list(BG)
    for k in range(1, 13):
        d = dt.date(2026, 11, 2) + dt.timedelta(days=4 * k)  # the bank guarantees start on 1 Oct and 1 Nov 2026
        due = (d + dt.timedelta(days=14)).isoformat()
        sup, depot = names[k % 5], f"Depot {DEPOTS[k % 6]} - {AB}"
        out.append({"title": f"PoC dummy PO {k:02d}", "supplier": sup, "company": CO, "transaction_date": d.isoformat(),
                    "schedule_date": due, "set_warehouse": depot, "currency": "INR", "conversion_rate": 1,
                    "custom_bank_guarantee": BG[sup], "docstatus": 1,
                    "items": [{"item_code": f"CSD-{(k * 2 + j) % 30 + 1:03d}", "qty": 20 + 5 * j, "rate": 150 + 10 * j + k,
                               "schedule_date": due, "warehouse": depot} for j in range(3)]})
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
         "ops": [_op("Supplier", "supplier_name", [{"supplier_name": s, "supplier_group": "Distributor", "supplier_type": "Company", "country": "India",
                                              "tax_id": f"DUMMYGSTIN{n:02d}", "custom_product_availability_months": 12,
                                              "custom_establishment_date": "2010-04-01", "custom_is_sole_marketer": "No",
                                              "custom_preferred_payment_method": "Cheque", "custom_risk_review_date": "2027-12-31",
                                              "custom_eligibility_criteria": [{"naming_series": "SE-.#####", "criterion": "Registered firm (dummy)", "response": "Yes"}],
                                              "custom_supporting_documents": [
                                                  {"custom_document_type": "Turnover and sales certificate", "custom_file": "/files/dummy-turnover-certificate.pdf",
                                                   "document_type": "Registration Certificate", "file": "/files/dummy-turnover-certificate.pdf"},
                                                  {"custom_document_type": "Factory location", "custom_file": "/files/dummy-factory-location.pdf",
                                                   "document_type": "Tax Certificate", "file": "/files/dummy-factory-location.pdf"}]} for n, s in enumerate(SUPPLIERS, 1)])]},
        {"id": "urcs", "title": "URC customers", "note": "10 fictional Unit Run Canteens",
         "ops": [_op("Customer", "customer_name", [{"customer_name": u, "customer_group": "Government", "territory": "India", "customer_type": "Company"} for u in URCS])]},
        {"id": "purchase_orders", "title": "Purchase orders", "note": "12 submitted orders over the year, for supply chain, budget and three-way-match demos",
         "ops": [_op("Purchase Order", "title", _pos())]},
    ]


def text_for(s: dict) -> str:
    return (f"PoC dummy data: {s['title']} ({s['note']}). All records are fictional. "
            f"[[studio-ops]]{json.dumps(s['ops'], separators=(',', ':'))}[[/studio-ops]]")


def count(s: dict) -> int:
    return sum(len(o["records"]) for o in s["ops"])
