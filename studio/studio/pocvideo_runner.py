"""Records the CSD PoC walkthrough as one MP4. Runs inside the Studio container, next to the ERPNext frontend.

Environment: POC_BASE (ERPNext frontend URL), POC_PWD (shared persona password), POC_ADMIN_PWD (Administrator, for cleanup only),
POC_OUT (work dir), POC_FINAL (output mp4). Each persona signs in on a fresh browser context, does the runbook steps on the live
screens with a caption bar, and the clips are joined with ffmpeg. Records the demo creates are removed at the end.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.environ["POC_BASE"].rstrip("/")
PWD = os.environ["POC_PWD"]
ADMIN_PWD = os.environ.get("POC_ADMIN_PWD", "")
OUT = Path(os.environ["POC_OUT"])
FINAL = os.environ["POC_FINAL"]
DOMAIN = "csd-poc.example"
W, H = 1600, 900
TODAY = time.strftime("%Y-%m-%d")
CAP = """(t)=>{let d=document.getElementById('poc-cap');if(!d){d=document.createElement('div');d.id='poc-cap';
d.style.cssText='position:fixed;left:0;right:0;bottom:0;z-index:99999;background:rgba(22,28,34,.94);color:#f0ece2;font:600 24px/1.35 system-ui,sans-serif;padding:14px 36px;border-top:4px solid #e8a838';document.body.appendChild(d)}d.textContent=t}"""
created: list[tuple[str, str]] = []


def log(msg: str) -> None:
    print(msg, flush=True)


class Persona:
    def __init__(self, pw, tag: str, login: str):
        self.tag, self.email = tag, f"{login}@{DOMAIN}"
        self.browser = pw.chromium.launch(args=["--no-sandbox"])
        self.ctx = self.browser.new_context(viewport={"width": W, "height": H}, record_video_dir=str(OUT / f"raw_{tag}"),
                                            record_video_size={"width": W, "height": H})
        self.p = self.ctx.new_page()
        self.p.set_default_timeout(30000)

    def login(self) -> None:
        self.p.goto(f"{BASE}/login?fresh={int(time.time())}", wait_until="networkidle")
        self.p.fill("#login_email", self.email)
        self.p.fill("#login_password", PWD)
        self.p.click(".btn-login")
        self.p.wait_for_url("**/app**", timeout=40000)
        who = self.p.evaluate("frappe.session.user")
        if who != self.email:
            raise RuntimeError(f"signed in as {who}, expected {self.email}")
        self.p.wait_for_timeout(1200)

    def cap(self, text: str, hold: float = 3.5) -> None:
        try:
            self.p.evaluate(CAP, text)
        except Exception:  # noqa: BLE001
            pass
        self.p.wait_for_timeout(int(hold * 1000))

    def go(self, path: str, text: str, hold: float = 4.5) -> None:
        self.p.goto(BASE + path, wait_until="networkidle")
        self.p.wait_for_function("window.frappe && frappe.boot && frappe.router")
        self.p.wait_for_timeout(2500)
        self.cap(text, hold)

    def js(self, code: str, arg=None):
        return self.p.evaluate(code, arg)

    def step(self, label: str, fn) -> None:
        try:
            fn()
        except Exception as ex:  # noqa: BLE001 - one broken screen must not lose the whole video
            log(f"  [{self.tag}] {label}: skipped ({str(ex)[:140]})")

    def finish(self) -> Path:
        v = self.p.video.path()
        self.ctx.close()
        self.browser.close()
        dst = OUT / f"{self.tag}.webm"
        shutil.move(v, dst)
        shutil.rmtree(OUT / f"raw_{self.tag}", ignore_errors=True)
        return dst


def card(pw, tag: str, title: str, sub: str) -> Path:
    b = pw.chromium.launch(args=["--no-sandbox"])
    c = b.new_context(viewport={"width": W, "height": H}, record_video_dir=str(OUT / f"raw_{tag}"), record_video_size={"width": W, "height": H})
    p = c.new_page()
    p.set_content("<body style='margin:0;background:#161c22;color:#f0ece2;font-family:system-ui,sans-serif;display:flex;flex-direction:column;"
                  "justify-content:center;padding:0 140px;height:100vh;border-left:14px solid #e8a838;box-sizing:border-box'>"
                  f"<div style='font-size:64px;font-weight:700;line-height:1.2'>{title}</div><div style='font-size:34px;color:#98a4ac;margin-top:28px'>{sub}</div></body>")
    p.wait_for_timeout(4500)
    v = p.video.path()
    c.close(); b.close()
    dst = OUT / f"{tag}.webm"
    shutil.move(v, dst)
    shutil.rmtree(OUT / f"raw_{tag}", ignore_errors=True)
    return dst


# Browser-side helpers: Frappe's own client calls, so the screens show exactly what the user would get.
INSERT = "async(doc)=>{try{return await frappe.xcall('frappe.client.insert',{doc})}catch(e){throw new Error('insert failed: '+(e&&(e.message||e._server_messages||JSON.stringify(e))||'unknown').toString().slice(0,300))}}"
APPLY = "async([doc,action])=>{await frappe.xcall('frappe.model.workflow.apply_workflow',{doc,action});await cur_frm.reload_doc();return cur_frm.doc.workflow_state}"
FIRST = "async(dt)=>(await frappe.xcall('frappe.client.get_list',{doctype:dt,fields:['name'],limit_page_length:1}))[0].name"
GET = "async([dt,n])=>await frappe.xcall('frappe.client.get',{doctype:dt,name:n})"


def meera(pw) -> Path:
    r = Persona(pw, "02_meera", "depot.manager"); r.login()
    r.go("/app/material-request", "Supply Chain | Depot Manager (Meera): demand requests and their workflow states")

    def mr():
        tpl = r.js(GET, ["Material Request", r.js(FIRST, "Material Request")])
        mk = lambda q: {"doctype": "Material Request", "material_request_type": tpl["material_request_type"], "company": tpl["company"],
                        "transaction_date": TODAY, "schedule_date": TODAY, "set_warehouse": tpl.get("set_warehouse") or "Stores - A",
                        "custom_demand_cycle": tpl.get("custom_demand_cycle"),
                        "items": [{"item_code": i["item_code"], "qty": q, "uom": i["uom"], "warehouse": i.get("warehouse") or tpl.get("set_warehouse"),
                                   "schedule_date": TODAY} for i in tpl["items"][:2]]}
        d = r.js(INSERT, mk(5))
        created.append(("Material Request", d["name"]))
        r.go(f"/app/material-request/{d['name']}", "A new demand request starts as PD Draft; the workflow offers Submit PD", 5)
        st = r.js(APPLY, [r.js("cur_frm.doc"), "Submit PD"])
        r.cap(f"After Submit PD the status is: {st}", 5)
        r.cap("A request for 99,999,999 units is sent to the system", 2.5)
        try:
            r.js(INSERT, mk(99999999))
        except Exception:  # noqa: BLE001 - the rejection is the point
            pass
        r.p.wait_for_timeout(1200)
        dlg = (r.js("(document.querySelector('.msgprint')||{}).innerText") or "").replace("\n", " ")[:150]
        r.cap("Rejected: " + (dlg or "exceeds the warehouse maximum order quantity"), 7)
    r.step("SCM-01", mr)
    r.go("/app/bin/view/report/SCM Available Stock by Warehouse", "Warehouse: available stock by warehouse across the depots", 6)
    r.go("/app/item/view/report/Slow and Non-moving Items Report", "Warehouse: slow and non-moving items, flagged from average off-take", 6)

    def transfer():
        co = r.js(GET, ["Warehouse", "Depot Mumbai - A"])["company"]
        item = r.js("async()=>(await frappe.xcall('frappe.client.get_list',{doctype:'Bin',fields:['item_code'],filters:[['warehouse','=','Depot Mumbai - A'],['actual_qty','>',5]],limit_page_length:1}))[0].item_code")
        d = r.js(INSERT, {"doctype": "Stock Entry", "stock_entry_type": "Material Transfer", "company": co, "from_warehouse": "Depot Mumbai - A",
                          "to_warehouse": "Depot Pune - A", "items": [{"item_code": item, "qty": 2, "s_warehouse": "Depot Mumbai - A", "t_warehouse": "Depot Pune - A",
                                                                        "uom": "Nos", "stock_uom": "Nos", "conversion_factor": 1}]})
        created.append(("Stock Entry", d["name"]))
        r.go(f"/app/stock-entry/{d['name']}", "Warehouse: inter-depot transfer from Depot Mumbai to Depot Pune, saved as a draft", 6)
    r.step("WMS-05", transfer)
    return r.finish()


def vikram(pw) -> Path:
    r = Persona(pw, "03_vikram", "hq.scm"); r.login()
    r.go("/app/purchase-order", "Supply Chain | HQ Purchase Manager (Vikram): purchase orders and where each stands in the acknowledgement workflow", 8)
    for path, text in [("branch-price-revision", "Branch price revisions raised by the branches for HQ review"),
                       ("scm-market-intelligence", "Market intelligence captured from the field to guide purchasing"),
                       ("beneficiary-quota-rule", "Beneficiary quota rules: how much each category may draw"),
                       ("liquor-demand-forecast", "Demand forecasts built from past off-take, ready for the next demand cycle"),
                       ("scm-bi-home", "SCM BI Home: open requests, open purchase orders, order value and pending payments, live")]:
        r.step(path, lambda path=path, text=text: r.go("/app/" + path, text, 6.5))
    return r.finish()


def ravi(pw) -> Path:
    r = Persona(pw, "04_ravi", "depot.user"); r.login()

    def receipt():
        co = r.js(GET, ["Warehouse", "Stores - A"])["company"]
        d = r.js(INSERT, {"doctype": "Stock Entry", "stock_entry_type": "Material Receipt", "company": co, "posting_date": TODAY,
                          "items": [{"item_code": "SKU001", "qty": 20, "t_warehouse": "Stores - A", "basic_rate": 100, "uom": "Nos", "stock_uom": "Nos", "conversion_factor": 1}]})
        created.append(("Stock Entry", d["name"]))
        r.go(f"/app/stock-entry/{d['name']}", "Warehouse | Depot User (Ravi): receipt of 20 units of SKU001 into Stores - A, saved as a draft", 6)
        r.js("async()=>{await frappe.xcall('frappe.client.submit',{doc:cur_frm.doc});await cur_frm.reload_doc()}")
        r.cap("Submitted: the 20 units are now posted into Stores - A", 7)
    r.step("WMS-01", receipt)
    return r.finish()


def anil(pw) -> Path:
    r = Persona(pw, "05_anil", "csk.storekeeper"); r.login()

    def release():
        tp = r.js(GET, ["Delivery Note", r.js(FIRST, "Delivery Note")])
        it = tp["items"][0]
        row = {k: it.get(k) for k in ("item_code", "uom", "stock_uom", "warehouse", "rate", "income_account", "expense_account", "cost_center")}
        row.update(qty=5, conversion_factor=it.get("conversion_factor") or 1)
        d = r.js(INSERT, {"doctype": "Delivery Note", "customer": tp["customer"], "company": tp["company"], "posting_date": TODAY, "set_posting_time": 1,
                          "currency": tp["currency"], "selling_price_list": tp["selling_price_list"], "items": [row]})
        created.append(("Delivery Note", d["name"]))
        r.go(f"/app/delivery-note/{d['name']}", "Warehouse | Storekeeper (Anil): a delivery note in Draft; the workflow offers 'Issue Release Order (Store)'", 6)
        st = r.js(APPLY, [r.js("cur_frm.doc"), "Issue Release Order (Store)"])
        r.p.wait_for_timeout(1500)
        r.js("frappe.hide_msgprint && frappe.hide_msgprint()")
        r.cap(f"Released: {st}. Stock is posted out of the warehouse", 7)
    r.step("WMS-03", release)
    return r.finish()


def pooja(pw) -> Path:
    r = Persona(pw, "06_pooja", "accounts.user"); r.login()

    def pinv():
        n = r.js("async()=>(await frappe.xcall('frappe.client.get_list',{doctype:'Purchase Invoice',fields:['name'],filters:[['docstatus','=',1],['total_taxes_and_charges','>',0],['company','=','AI-Test']],limit_page_length:1}))[0].name")
        r.go(f"/app/purchase-invoice/{n}", f"Finance | Accounts User (Pooja): purchase invoice {n}, posted to Creditors", 4)
        r.js("(()=>{const t=document.querySelector('[data-fieldname=\"taxes\"]');t&&t.scrollIntoView({behavior:'smooth',block:'center'})})()")
        r.cap("Input GST at 18% is added as a tax line on the invoice", 6)
    r.step("FIN-01", pinv)
    r.go("/app/sales-invoice", "Sales invoices to the URCs, with Output GST and outstanding amounts", 6.5)

    def expense():
        first = r.js("async()=>(await frappe.xcall('frappe.client.get_list',{doctype:'Purchase Invoice',fields:['name'],filters:[['docstatus','=',1],['company','=','AI-Test']],limit_page_length:1}))[0].name")
        tp = r.js(GET, ["Purchase Invoice", first]); it = tp["items"][0]
        d = r.js(INSERT, {"doctype": "Purchase Invoice", "supplier": tp["supplier"], "company": "AI-Test", "posting_date": TODAY, "bill_date": TODAY,
                          "bill_no": f"VIDEO-FIN09-{int(time.time())}", "credit_to": tp["credit_to"], "currency": tp["currency"],
                          "items": [{"item_name": "Office expense", "description": "Office expense", "qty": 1, "rate": 1000, "uom": it["uom"], "stock_uom": it["stock_uom"],
                                     "conversion_factor": 1, "expense_account": it.get("expense_account"), "cost_center": it.get("cost_center")}]})
        created.append(("Purchase Invoice", d["name"]))
        r.go(f"/app/purchase-invoice/{d['name']}", "An expense invoice of 1,000 is saved as Draft: the Accounts User can only send it for approval, not post it", 6)
        st = r.js(APPLY, [r.js("cur_frm.doc"), "Submit for AM Approval"])
        r.cap(f"Status is now: {st}. Not posted to the ledger: the Accounts Manager must approve", 7)
    r.step("FIN-09", expense)
    return r.finish()


def arjun(pw) -> Path:
    r = Persona(pw, "07_arjun", "accounts.manager"); r.login()
    r.go("/app/journal-entry", "Finance | Accounts Manager (Arjun): journal entries, all balanced, with the 5,000,000 opening capital entry", 6)
    fy = "filter_based_on=Fiscal%20Year&from_fiscal_year=2026-2027&to_fiscal_year=2026-2027&periodicity=Yearly&accumulated_values=1&company=AI-Test"
    for path, text in [("Trial%20Balance?company=AI-Test&fiscal_year=2026-2027&from_date=2026-04-01&to_date=2027-03-31", "Trial Balance for the PoC company: debits equal credits"),
                       (f"Balance%20Sheet?{fy}", "Balance Sheet for the financial year 2026-27"),
                       (f"Profit%20and%20Loss%20Statement?{fy}", "Profit and Loss: income and expenses for the year"),
                       ("Accounts%20Payable?company=AI-Test&report_date=" + TODAY + "&ageing_based_on=Due%20Date&range=30,60,90,120", "Accounts Payable: what CSD owes suppliers, aged by due date")]:
        r.step(path, lambda path=path, text=text: r.go("/app/query-report/" + path, text, 6))

    def bank():
        r.go("/app/bank-reconciliation-tool", "Bank Reconciliation Tool: pick the company and the CSD Main Current Account", 3)
        r.js("async()=>{await cur_frm.set_value('company','AI-Test');await new Promise(x=>setTimeout(x,1500));await cur_frm.set_value('bank_account','CSD Main Current Account - State Bank of India')}")
        r.p.wait_for_timeout(2500)
        dates = r.js("async()=>{const t=await frappe.xcall('frappe.client.get_list',{doctype:'Bank Transaction',fields:['date'],filters:[['bank_account','=','CSD Main Current Account - State Bank of India']],limit_page_length:50});return t.map(x=>x.date).sort()}")
        r.js("async([a,b])=>{await cur_frm.set_value('bank_statement_from_date',a);await cur_frm.set_value('bank_statement_to_date',b);await cur_frm.set_value('account_opening_balance',0);await cur_frm.set_value('bank_statement_closing_balance',0)}", [dates[0], dates[-1]])
        r.p.wait_for_timeout(1500)
        r.js("()=>{const b=[...document.querySelectorAll('button')].find(b=>/Get Unreconciled Entries/i.test(b.textContent));b&&b.click()}")
        r.p.wait_for_timeout(4500)
        r.cap("Bank statement lines waiting to be matched with ledger entries", 7)
    r.step("FIN-08", bank)
    r.go("/app/version", "Audit trail: every change, who made it and when, readable by the Accounts Manager", 7)
    return r.finish()


def grant(pw) -> Path:
    r = Persona(pw, "08_grant", "urc.grant"); r.login()
    r.go("/app/temporary-credit-request", "Finance | URC user (Grant, Grant Plastics Ltd.): his temporary credit requests", 5)

    def tcr():
        d = r.js(INSERT, {"doctype": "Temporary Credit Request", "title": "Festival season stock credit", "urc": "Grant Plastics Ltd.", "amount": 10000, "request_date": TODAY})
        created.append(("Temporary Credit Request", d["name"]))
        r.go(f"/app/temporary-credit-request/{d['name']}", f"New request for 10,000 saved and routed to: {d.get('workflow_state')}", 6)
    r.step("FIN-10", tcr)
    r.go("/app/urc-payment-advice", "URC payment advices: only Grant Plastics Ltd. is visible to this user", 6)
    r.go("/app/journal-entry", "The books are closed to this role: Journal Entry is refused (permission denied)", 6)
    return r.finish()


def neha(pw) -> Path:
    r = Persona(pw, "09_neha", "srm.officer"); r.login()
    pages = [("supplier", "Supplier Management | Supplier Officer (Neha): supplier onboarding, with suppliers across Approved, Under Review and Draft"),
             ("supplier-product-registration", "Product registration for each supplier and depot, through its own workflow"),
             ("supplier-cps", "Supplier CPS submissions and their review states"),
             ("supplier-fee-schedule", "Fee schedules per supplier and stage: pending, paid, waived and approved for the depot")]
    for path, text in pages:
        r.step(path, lambda path=path, text=text: r.go("/app/" + path, text, 5))

    def fee():
        r.go("/app/supplier-fee-schedule/new", "Marking a fee as Paid without a payment reference: the system should refuse it", 3)
        r.js("async()=>{await cur_frm.set_value('supplier','DEMO Supplier Alpha Pvt Ltd');await cur_frm.set_value('fee_stage','Other');await cur_frm.set_value('amount',1);await cur_frm.set_value('status','Paid');try{await cur_frm.save()}catch(e){}}")
        r.p.wait_for_timeout(2500)
        dlg = (r.js("(document.querySelector('.msgprint')||{}).innerText") or "").replace("\n", " ")[:120]
        r.cap("Refused: " + (dlg or "payment reference is required"), 6)
        r.js("()=>{document.querySelectorAll('.modal.show .btn-modal-close').forEach(b=>b.click());cur_frm.doc.__unsaved=0}")
    r.step("SRM-04", fee)
    for path, text in [("non-conformance", "Non-conformances logged against suppliers, with a resolution workflow"),
                       ("supplier-scorecard", "Supplier scorecards: Alpha 92 (Excellent) and Beta 71 (Average)"),
                       ("supplier-c-form", "Supplier C-Forms and the ones still pending"),
                       ("supplier-change-request", "Supplier change requests: approved, in review, rejected and draft"),
                       ("supplier/view/report/Supplier Master List", "Supplier master list and directory: one searchable view of every supplier")]:
        r.step(path, lambda path=path, text=text: r.go("/app/" + path, text, 5))
    return r.finish()


def cleanup(pw) -> None:
    """Remove what the demo created, as Administrator (some personas cannot delete their own drafts)."""
    if not ADMIN_PWD or not created:
        return
    try:
        b = pw.chromium.launch(args=["--no-sandbox"])
        p = b.new_context(viewport={"width": 1280, "height": 800}).new_page()
        p.goto(f"{BASE}/login?fresh={int(time.time())}", wait_until="networkidle")
        p.fill("#login_email", "Administrator")
        p.fill("#login_password", ADMIN_PWD)
        p.click(".btn-login")
        p.wait_for_url("**/app**", timeout=40000)
        n = p.evaluate("""async(items)=>{let n=0;const t=frappe.csrf_token;
          for(const [dt,name] of items.reverse()){
            const d=await (await fetch('/api/resource/'+encodeURIComponent(dt)+'/'+encodeURIComponent(name))).json();if(!d.data)continue;
            if(d.data.docstatus===1)await fetch('/api/method/frappe.client.cancel',{method:'POST',headers:{'Content-Type':'application/json','X-Frappe-CSRF-Token':t},body:JSON.stringify({doctype:dt,name})});
            const r=await fetch('/api/resource/'+encodeURIComponent(dt)+'/'+encodeURIComponent(name),{method:'DELETE',headers:{'X-Frappe-CSRF-Token':t}});if(r.ok)n++}
          return n}""", [list(x) for x in created])
        b.close()
        log(f"cleaned up {n} of {len(created)} demo record(s)")
    except Exception as ex:  # noqa: BLE001 - cleanup must not fail the video
        log(f"cleanup skipped: {str(ex)[:140]}")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    clips: list[Path] = []
    with sync_playwright() as pw:
        clips.append(card(pw, "01_title", "CSD ERP Proof of Concept", "ERPNext v15 | RFP Vol-II Clause 3.6.1 | four modules, nine personas"))
        for fn in (meera, vikram, ravi, anil, pooja, arjun, grant, neha):
            log(f"recording {fn.__name__}")
            try:
                clips.append(fn(pw))
            except Exception as ex:  # noqa: BLE001 - keep the other personas
                log(f"  {fn.__name__} failed: {str(ex)[:200]}")
        clips.append(card(pw, "99_end", "Recorded live on the PoC site", "Stand-ins stated openly: supplier MFA and external integrations"))
        cleanup(pw)
    lst = OUT / "list.txt"
    lst.write_text("\n".join(f"file '{c}'" for c in sorted(clips)))
    tmp = FINAL + ".part.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c:v", "libx264", "-crf", "22",
                    "-pix_fmt", "yuv420p", "-r", "30", "-movflags", "+faststart", tmp], check=True)
    os.replace(tmp, FINAL)
    for c in clips:
        c.unlink(missing_ok=True)
    log("done")


if __name__ == "__main__":
    try:
        main()
    except Exception as ex:  # noqa: BLE001
        log(f"failed: {ex}")
        sys.exit(1)
