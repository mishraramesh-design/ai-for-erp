"""Persona test runner: proves what each role can and cannot do, with no passwords and no browser.

Open /api/method/csd_customizations.persona_tests.run while signed in as Administrator (or run
`bench --site <site> execute csd_customizations.persona_tests.run`). It acts as each demo user in turn
(frappe.set_user), checks screens and permissions, runs the main approval flows, deletes everything it created
and returns a pass/fail list.

Demo only: it refuses to run once the sandbox switch "custom_sandbox_otp_off" (System Settings) is on, which is
the same switch that turns the demonstration shortcuts off before real use."""
import frappe

DOMAIN = "@csd-poc.example"

# (user, workspace title that must appear in the sidebar)
HOMES = [
    ("depot.manager", "Depot Manager Home"), ("csk", "Storekeeper Home"), ("aao.bills", "Bills and Payments Home"),
    ("fund.controller", "Finance Control Room"), ("depot.invoice", "Depot Invoice Home"), ("depot.cashier", "Cash and Imprest Home"),
    ("dgm", "Approver Home"), ("srm.officer", "Supplier Management Home"), ("budget.section", "Budget and Cash Home"),
    ("ifa", "Approver Home"), ("gm", "Approver Home"), ("section.head", "PRGO and Allocation Home"),
]
# (user, doctype, ptype, expected) - expected True means the permission must be there
PERMS = [
    ("depot.invoice", "Purchase Receipt", "read", True), ("depot.invoice", "BFA", "read", True), ("depot.invoice", "Payment Entry", "read", True),
    ("depot.invoice", "PRGO", "create", False), ("depot.invoice", "Payment Entry", "create", False),
    ("depot.cashier", "Imprest Consolidation", "read", True), ("depot.cashier", "Payment Entry", "read", True),
    ("depot.cashier", "BFA", "read", False), ("depot.cashier", "PRGO", "create", False),
    ("accounts.manager", "Correction Request", "read", True), ("accounts.manager", "Correction Request", "create", False),
    ("cash.book", "Correction Request", "create", True),
    ("budget.section", "Budget Proposal", "create", True), ("budget.section", "Fund Allocation", "create", True),
    ("budget.section", "Budget Reappropriation", "create", True), ("budget.section", "Correction Request", "create", False),
    ("dgm", "Budget Reappropriation", "create", False), ("gm", "Budget Proposal", "create", False),
    ("ifa", "PRGO", "create", False), ("section.head", "PRGO", "create", True), ("section.head", "BFA", "create", False),
    ("aao.bills", "BFA", "create", True), ("aao.bills", "PRGO", "create", False), ("depot.manager", "PRGO", "create", False),
    ("srm.officer", "Case", "create", True), ("srm.officer", "Supplier Registration", "create", True),
    ("fund.controller", "Correction Request", "create", False),
    ("supplier.alpha", "Supplier Product Registration", "read", True), ("supplier.alpha", "PO Supplier Response", "create", True),
    ("supplier.alpha", "PRGO", "create", False), ("urc.grant", "Supplier Product Registration", "read", False),
]


def _u(short):
    return short + DOMAIN


def _as(user):
    frappe.set_user(_u(user) if "@" not in user else user)


def _check(results, name, ok, detail=""):
    results.append({"check": name, "pass": bool(ok), "detail": str(detail)[:200]})


def _first(doctype, filters=None, fields=("name",)):
    rows = frappe.get_all(doctype, filters=filters or {}, fields=list(fields), limit=1)
    return rows[0] if rows else None


def _act(doc, action):
    from frappe.model.workflow import apply_workflow
    return apply_workflow(doc, action)


def _refused(fn):
    try:
        fn()
    except Exception as e:  # validation or permission error counts as a refusal
        return True, str(e)[:160]
    return False, "was allowed"


def _correction_flow(results, made):
    pe = _first("Payment Entry", fields=("name", "paid_amount"))
    acc = _first("Account", {"is_group": 0})
    if not (pe and acc):
        return _check(results, "flow: correction request", False, "no Payment Entry or Account to test with")
    _as("cash.book")
    d = frappe.get_doc({"doctype": "Correction Request", "naming_series": "CORR-.YYYY.-.####-.#####", "document_type": "Payment Entry",
                        "document_name": pe.name, "correction": "Persona runner test"}).insert()
    made.append(("Correction Request", d.name))
    _as("ifa")
    refused, why = _refused(lambda: _act(frappe.get_doc("Correction Request", d.name), "Approve Correction"))
    _check(results, "flow: IFA cannot approve a correction without head, amount and reason", refused, why)
    _as("cash.book")
    d = frappe.get_doc("Correction Request", d.name)
    d.custom_original_amount = pe.paid_amount
    d.custom_corrected_head = acc.name
    d.custom_corrected_amount = pe.paid_amount
    d.custom_correction_reason = "Persona runner test"
    d.save()
    _as("ifa")
    d = _act(frappe.get_doc("Correction Request", d.name), "Approve Correction")
    _check(results, "flow: IFA approves a complete correction", d.workflow_state == "Approved", d.workflow_state)


def _reapp_flow(results, made):
    bp = _first("Budget Proposal", fields=("name", "financial_year", "cost_center"))
    if not bp:
        return _check(results, "flow: re-appropriation", False, "no Budget Proposal to copy from")
    _as("budget.section")
    d = frappe.get_doc({"doctype": "Budget Reappropriation", "financial_year": bp.financial_year, "from_cost_center": bp.cost_center,
                        "to_cost_center": bp.cost_center, "amount": 5000, "reason": "Persona runner test"}).insert()
    made.append(("Budget Reappropriation", d.name))
    d = _act(d, "Send to DGM")
    _check(results, "flow: Budget Section sends re-appropriation to DGM", d.workflow_state == "DGM Review", d.workflow_state)
    _as("dgm")
    d = _act(frappe.get_doc("Budget Reappropriation", d.name), "Forward to IFA")
    _check(results, "flow: DGM forwards to IFA", d.workflow_state == "IFA Review", d.workflow_state)


@frappe.whitelist()
def run():
    original = frappe.session.user
    if "System Manager" not in frappe.get_roles(original):
        frappe.throw("Only a System Manager may run the persona tests.", frappe.PermissionError)
    if frappe.db.get_single_value("System Settings", "custom_sandbox_otp_off"):
        frappe.throw("Persona tests are a demonstration tool and are switched off with the sandbox switch.", frappe.PermissionError)
    results, made = [], []
    try:
        for user, title in HOMES:
            if not frappe.db.exists("User", _u(user)):
                _check(results, "home: " + user, False, "demo user missing")
                continue
            _as(user)
            from frappe.desk.desktop import get_workspace_sidebar_items
            titles = [p.get("title") for p in (get_workspace_sidebar_items() or {}).get("pages", [])]
            _check(results, "home: %s sees %s" % (user, title), title in titles, "")
        for user, dt, ptype, expected in PERMS:
            if not frappe.db.exists("User", _u(user)):
                _check(results, "perm: " + user, False, "demo user missing")
                continue
            if not frappe.db.exists("DocType", dt):
                _check(results, "perm: %s %s %s" % (user, ptype, dt), False, "document type not found")
                continue
            got = bool(frappe.has_permission(dt, ptype, user=_u(user)))
            _check(results, "perm: %s %s %s %s" % (user, "can" if expected else "cannot", ptype, dt), got == expected, "has" if got else "does not have")
        for flow in (_correction_flow, _reapp_flow):
            try:
                flow(results, made)
            except Exception as e:
                _check(results, "flow: " + flow.__name__, False, e)
    finally:
        frappe.set_user("Administrator")
        for dt, name in reversed(made):
            try:
                frappe.delete_doc(dt, name, force=True)
            except Exception:
                pass
        frappe.db.commit()
        frappe.set_user(original)
    failed = [r for r in results if not r["pass"]]
    return {"passed": len(results) - len(failed), "failed": len(failed), "total": len(results), "failures": failed, "results": results}
