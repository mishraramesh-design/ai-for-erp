"""Dummy outside systems for the CSD PoC: bank, payment gateway, invoice reader (OCR), GST portal,
VAT portal, PAN verification, e-Jeevan Pramaan, specification reader and e-BG service.
One small service, standard library only. Every call is logged and shown at /  (the log screen).
Real systems replace this by changing the address ERPNext posts to. Dummy data only."""
import json, re, sqlite3, time, uuid, os, html, threading, urllib.request, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DB = os.environ.get("POC_DB", "/data/poc_external.db")
os.makedirs(os.path.dirname(DB), exist_ok=True)
con = sqlite3.connect(DB, check_same_thread=False)
con.execute("create table if not exists log(id integer primary key, at text, system text, method text, path text, request text, status int, response text)")
con.execute("create table if not exists payments(ref text primary key, at text, beneficiary text, account text, amount real, status text, utr text, note text)")
con.commit()
MAX_SINGLE = float(os.environ.get("BANK_SINGLE_PAYMENT_LIMIT", "5000000"))

# dummy GST register: a few GSTINs, the rest are reported as not found
GST = {"27AAAAA0000A1Z5": ("DEMO Supplier Alpha Pvt Ltd", "Active", "Maharashtra"),
       "29BBBBB1111B1Z6": ("DEMO Supplier Beta Foods Ltd", "Active", "Karnataka"),
       "07CCCCC2222C1Z7": ("DEMO Supplier Gamma Beverages Pvt Ltd", "Cancelled", "Delhi")}

# dummy PAN register (same three demo suppliers as the GST register: PAN is characters 3 to 12 of the GSTIN)
PAN = {"AAAAA0000A": ("DEMO Supplier Alpha Pvt Ltd", "Valid"),
       "BBBBB1111B": ("DEMO Supplier Beta Foods Ltd", "Valid"),
       "CCCCC2222C": ("DEMO Supplier Gamma Beverages Pvt Ltd", "Inoperative")}

def log(system, method, path, req, status, resp):
    con.execute("insert into log(at,system,method,path,request,status,response) values(?,?,?,?,?,?,?)",
                (time.strftime("%Y-%m-%d %H:%M:%S"), system, method, path, req[:2000], status, json.dumps(resp)[:2000]))
    con.commit()

def bank_pay(body):
    amt = float(body.get("amount", 0)); ref = body.get("reference") or str(uuid.uuid4())[:8]
    if amt <= 0: return 400, {"status": "Rejected", "reason": "Amount must be positive"}
    if not body.get("beneficiary_account"): return 400, {"status": "Rejected", "reason": "Beneficiary account missing"}
    if amt > MAX_SINGLE: st, utr, note = "Rejected", None, "Above single payment limit"
    else: st, utr, note = "Paid", "UTR" + uuid.uuid4().hex[:10].upper(), "Credited to beneficiary (dummy bank)"
    con.execute("insert or replace into payments values(?,?,?,?,?,?,?,?)", (ref, time.strftime("%Y-%m-%d %H:%M:%S"),
                body.get("beneficiary", ""), body.get("beneficiary_account", ""), amt, st, utr, note)); con.commit()
    return 200, {"reference": ref, "status": st, "utr": utr, "message": note}

def bank_statement():
    rows = con.execute("select at,ref,beneficiary,amount,status,utr from payments where status='Paid' order by at").fetchall()
    return 200, {"statement": [{"date": r[0][:10], "reference": r[1], "description": "NEFT to " + r[2], "debit": r[3], "credit": 0, "utr": r[5]} for r in rows]}

def gateway_checkout(body):
    amt = float(body.get("amount", 0)); ok = amt > 0 and not str(body.get("card_last4", "")).endswith("0000")
    return 200, {"order_id": "GW" + uuid.uuid4().hex[:8].upper(), "status": "Paid" if ok else "Failed",
                 "gateway_reference": "PAY" + uuid.uuid4().hex[:10].upper() if ok else None,
                 "message": "Payment captured (dummy gateway)" if ok else "Declined (dummy gateway; card ending 0000 always declines)"}

def ocr_lines(text):
    """Line items: rows written as 'description | qty | rate | amount' or 'description qty 10 rate 50 amount 500'."""
    rows = []
    num = r"([\d,]+(?:\.\d+)?)"
    for ln in text.splitlines():
        m = re.match(r"^\s*(?:\d+[.)]\s*)?([^|]+?)\s*\|\s*" + num + r"\s*\|\s*" + num + r"\s*\|\s*" + num + r"\s*$", ln) or \
            re.match(r"^\s*(?:\d+[.)]\s*)?(.+?)\s+qty[:\s]*" + num + r"\s+rate[:\s]*" + num + r"\s+(?:amount|amt)[:\s]*" + num + r"\s*$", ln, re.I)
        if m and not re.match(r"\s*(description|item)\b", m.group(1), re.I):
            q, r_, a = (float(x.replace(",", "")) for x in m.groups()[1:])
            rows.append({"description": m.group(1).strip(), "qty": q, "rate": r_, "amount": a})
    return rows

def ocr_invoice(body):
    text = body.get("text", "")  # stands in for the text layer read from the PDF
    def f(p): m = re.search(p, text, re.I); return m.group(1).strip() if m else None
    return 200, {"invoice_no": f(r"invoice\s*(?:no|number|#)[:\s]*([\w\-/]+)"), "invoice_date": f(r"date[:\s]*([\d\-/]+)"),
                 "gstin": f(r"gstin[:\s]*(\w{15})"), "po_no": f(r"po\s*(?:no|number)?[:\s]*([\w\-/]+)"),
                 "total": f(r"total[:\s]*(?:rs\.?|inr|₹)?\s*([\d,\.]+)"), "lines": ocr_lines(text), "confidence": 0.93, "engine": "dummy-ocr"}

ERP_URL = os.environ.get("ERP_URL", "http://backend:8000")
ERP_SITE = os.environ.get("ERP_SITE", "erp.local")

def write_back(capture, ocr, gst):
    """PoC only: call ERPNext back on the same server, no login (Guest is allowed on Invoice Capture only)."""
    tot = ocr.get("total")
    fields = {"invoice_no": ocr.get("invoice_no"), "invoice_date": ocr.get("invoice_date"), "supplier_gstin": ocr.get("gstin"),
              "po_reference": ocr.get("po_no"), "invoice_total": float(tot.replace(",", "")) if tot else None,
              "extraction_confidence": (ocr.get("confidence") or 0) * 100, "gst_status": gst.get("status"),
              "gst_legal_name": gst.get("legal_name", ""), "capture_status": "Extracted - supplier to verify"}
    lines = ocr.get("lines") or []
    if lines:
        fields["line_items"] = "\n".join("%s | qty %g | rate %g | amount %g" % (l["description"], l["qty"], l["rate"], l["amount"]) for l in lines)
    req = urllib.request.Request(ERP_URL + "/api/resource/Invoice%20Capture/" + urllib.parse.quote(capture), method="PUT",
                                 data=json.dumps({k: v for k, v in fields.items() if v is not None}).encode(),
                                 headers={"Content-Type": "application/json", "X-Frappe-Site-Name": ERP_SITE, "Host": ERP_SITE})
    try:
        with urllib.request.urlopen(req, timeout=15) as r: code, out = r.status, "written back to " + capture
    except Exception as e: code, out = 0, "write back failed: %s" % e
    log("erp-callback", "PUT", "/api/resource/Invoice Capture/" + capture, json.dumps(fields), code, {"result": out})

PREFILLED = set()

def prefill_registration(name, gstin):
    """Supplier registration pre-fill from the GST portal (PoC: same-server callback, no login)."""
    code, g = gst_lookup(gstin or "")
    fields = {"gstin_verified": 1 if g.get("status") == "Active" else 0}
    if code == 200:
        fields["company_name"] = g.get("legal_name")
        fields["address"] = "Registered state: " + str(g.get("state"))
        fields["pan"] = gstin[2:12]
    req = urllib.request.Request(ERP_URL + "/api/resource/Supplier%20Registration/" + urllib.parse.quote(name), method="PUT",
                                 data=json.dumps(fields).encode(),
                                 headers={"Content-Type": "application/json", "X-Frappe-Site-Name": ERP_SITE, "Host": ERP_SITE})
    try:
        with urllib.request.urlopen(req, timeout=15) as r: st, out = r.status, "pre-filled " + name
    except Exception as e: st, out = 0, "pre-fill failed: %s" % e
    log("erp-callback", "PUT", "/api/resource/Supplier Registration/" + name, json.dumps(fields), st, {"result": out, "gst": g})

PAN_DONE = set()

def pan_lookup(pan):
    r = PAN.get((pan or "").upper())
    if not r: return 404, {"pan": pan, "status": "Not found"}
    return 200, {"pan": pan, "name": r[0], "status": r[1]}

def verify_registration_pan(name, pan):
    """PAN check for a supplier registration (PoC: same-server callback, no login). Ticks 'PAN verified' only for a valid PAN."""
    code, r = pan_lookup(pan)
    fields = {"pan_verified": 1 if r.get("status") == "Valid" else 0}
    req = urllib.request.Request(ERP_URL + "/api/resource/Supplier%20Registration/" + urllib.parse.quote(name), method="PUT",
                                 data=json.dumps(fields).encode(),
                                 headers={"Content-Type": "application/json", "X-Frappe-Site-Name": ERP_SITE, "Host": ERP_SITE})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp: st, out = resp.status, "PAN checked for " + name
    except Exception as e: st, out = 0, "PAN check failed: %s" % e
    log("erp-callback", "PUT", "/api/resource/Supplier Registration/" + name, json.dumps(fields), st, {"result": out, "pan": r})

def gst_lookup(gstin):
    r = GST.get(gstin.upper())
    if not r: return 404, {"gstin": gstin, "status": "Not found"}
    return 200, {"gstin": gstin, "legal_name": r[0], "status": r[1], "state": r[2]}

# dummy VAT register, e-Jeevan Pramaan, specification reader and e-BG service (very simple, in memory plus the call log)
VAT = {"Maharashtra": 13.5, "Karnataka": 14.5, "Delhi": 12.5}
INDEX = {("groceries", "staples"): "IDX-GRO-001", ("groceries", "beverages"): "IDX-GRO-002", ("personal care", "soap"): "IDX-PCR-001"}
EBG = {}

def vat_rate(state):
    r = VAT.get(state.strip().title())
    return (200, {"state": state, "vat_rate_percent": r}) if r is not None else (404, {"state": state, "status": "Not found"})

def vat_return(body):
    return 200, {"receipt": "VATRET-" + uuid.uuid4().hex[:8].upper(), "state": body.get("state"), "period": body.get("period"), "status": "Received"}

def jeevan_verify(pid):
    ok = bool(re.match(r"^JP-[A-Z0-9-]{6,}$", pid.upper()))
    return (200, {"id": pid, "status": "Valid", "valid_until": "2027-12-31"}) if ok else (404, {"id": pid, "status": "Not found"})

def spec_read(body):
    text = body.get("text", ""); out = {}
    for line in text.splitlines():
        if ":" in line:
            k, v = line.split(":", 1); out[k.strip().lower().replace(" ", "_")] = v.strip()
    code = INDEX.get((out.get("category", "").lower(), out.get("sub_category", "").lower()))
    out["index_code"] = code or "UNASSIGNED"
    return 200, out

def ebg_issue(body):
    i = "EBG-" + uuid.uuid4().hex[:8].upper()
    EBG[i] = {"id": i, "supplier": body.get("supplier"), "amount": body.get("amount"), "valid_to": body.get("valid_to"), "status": "Issued",
              "history": [{"at": time.strftime("%Y-%m-%d %H:%M:%S"), "event": "Issued"}]}
    return 200, EBG[i]

def ebg_update(i, body):
    e = EBG.get(i)
    if not e: return 404, {"id": i, "status": "Not found"}
    e["status"] = body.get("status", e["status"]); e["history"].append({"at": time.strftime("%Y-%m-%d %H:%M:%S"), "event": body.get("status", "Updated"), "note": body.get("note", "")})
    return 200, e

def page():
    rows = con.execute("select at,system,method,path,status,request,response from log order by id desc limit 200").fetchall()
    tr = "".join("<tr>" + "".join("<td>%s</td>" % html.escape(str(c)) for c in r) + "</tr>" for r in rows)
    return ("<!doctype html><meta charset=utf-8><title>CSD PoC dummy external systems</title>"
            "<style>body{font:13px sans-serif;margin:16px}td,th{border:1px solid #ccc;padding:3px 6px;vertical-align:top;max-width:380px;word-break:break-all}</style>"
            "<h2>Dummy external systems: bank, payment gateway, invoice reader, GST, PAN, VAT, e-Jeevan Pramaan, specification reader, e-BG</h2>"
            "<p>Calls received, newest first. Endpoints: GET /vat/rate/&lt;state&gt;, POST /vat/return, GET /jeevan/verify/&lt;id&gt;, POST /spec/read, POST /ebg/issue, GET /ebg/&lt;id&gt;, POST /ebg/&lt;id&gt;/update, POST /bank/payments, GET /bank/statement, POST /gateway/checkout, POST /ocr/invoice, GET /gst/gstin/&lt;GSTIN&gt;, GET and POST /pan/verify</p>"
            "<table><tr><th>Time<th>System<th>Method<th>Path<th>Status<th>Request<th>Response</tr>" + tr + "</table>").encode()

class H(BaseHTTPRequestHandler):
    def _send(self, code, obj, ctype="application/json"):
        b = obj if isinstance(obj, bytes) else json.dumps(obj).encode()
        self.send_response(code); self.send_header("Access-Control-Allow-Origin", "*"); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def _body(self):
        n = int(self.headers.get("Content-Length") or 0); raw = self.rfile.read(n).decode() if n else ""
        try: return raw, json.loads(raw) if raw else {}
        except Exception: return raw, {}
    def do_OPTIONS(self):
        self.send_response(204)
        for k, v in (("Access-Control-Allow-Origin", "*"), ("Access-Control-Allow-Methods", "GET, POST, OPTIONS"), ("Access-Control-Allow-Headers", "Content-Type")):
            self.send_header(k, v)
        self.end_headers()
    def do_GET(self):
        p = self.path.split("?")[0]
        if p in ("/", "/log"): return self._send(200, page(), "text/html; charset=utf-8")
        if p == "/health": return self._send(200, {"ok": True})
        if p == "/bank/statement": code, r = bank_statement(); log("bank", "GET", p, "", code, r); return self._send(code, r)
        m = re.match(r"/vat/rate/([\w %]+)$", p)
        if m: code, r = vat_rate(urllib.parse.unquote(m.group(1))); log("vat", "GET", p, "", code, r); return self._send(code, r)
        m = re.match(r"/jeevan/verify/([\w-]+)$", p)
        if m: code, r = jeevan_verify(m.group(1)); log("e-jeevan", "GET", p, "", code, r); return self._send(code, r)
        m = re.match(r"/ebg/(EBG-\w+)$", p)
        if m: e = EBG.get(m.group(1)); code, r = (200, e) if e else (404, {"status": "Not found"}); log("e-bg", "GET", p, "", code, r); return self._send(code, r)
        m = re.match(r"/pan/verify/(\w+)$", p)
        if m: code, r = pan_lookup(m.group(1)); log("pan", "GET", p, "", code, r); return self._send(code, r)
        m = re.match(r"/gst/gstin/(\w+)$", p)
        if m: code, r = gst_lookup(m.group(1)); log("gst", "GET", p, "", code, r); return self._send(code, r)
        self._send(404, {"error": "unknown path"})
    def do_POST(self):
        p = self.path.split("?")[0]; raw, body = self._body()
        if p == "/gst/prefill":
            gstin = (body.get("gstin") or "").strip().upper(); name = body.get("name")
            log("gst", "POST", p, raw, 200, {"gstin": gstin, "name": name})
            if name and gstin and name not in PREFILLED:  # the write-back saves the record again, so handle each record once
                PREFILLED.add(name); threading.Timer(3, prefill_registration, (name, gstin)).start()
            return self._send(200, {"accepted": True})
        if p == "/pan/verify":
            pan = (body.get("pan") or "").strip().upper(); name = body.get("name")
            code, r = pan_lookup(pan); log("pan", "POST", p, raw, code, r)
            if name and pan and name not in PAN_DONE:  # the write-back saves the record again, so handle each record once
                PAN_DONE.add(name); threading.Timer(4, verify_registration_pan, (name, pan)).start()
            return self._send(200, {"accepted": True, "result": r})
        m = re.match(r"/ebg/(EBG-\w+)/update$", p)
        if m: code, r = ebg_update(m.group(1), body); log("e-bg", "POST", p, raw, code, r); return self._send(code, r)
        table = {"/vat/return": ("vat", vat_return), "/spec/read": ("spec", spec_read), "/jeevan/verify": ("e-jeevan", lambda b: jeevan_verify(str(b.get("life_certificate_id") or b.get("id") or ""))), "/ebg/issue": ("e-bg", ebg_issue), "/bank/payments": ("bank", bank_pay), "/gateway/checkout": ("gateway", gateway_checkout), "/ocr/invoice": ("ocr", ocr_invoice)}
        if p in table:
            system, fn = table[p]
            # ERPNext webhooks may wrap the payload; accept both forms
            code, r = fn(body.get("data", body) if isinstance(body.get("data", None), dict) else body)
            log(system, "POST", p, raw, code, r)
            if system == "ocr" and body.get("capture") and code == 200:
                g = gst_lookup(r["gstin"])[1] if r.get("gstin") else {}
                threading.Timer(3, write_back, (body["capture"], r, g)).start()  # after ERPNext has committed the new record
            return self._send(code, r)
        self._send(404, {"error": "unknown path"})
    def log_message(self, *a): pass

if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8090"))), H).serve_forever()
