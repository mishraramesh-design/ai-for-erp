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
    ("boa.member", "Board Meetings Home"), ("boa.member", "Screening and Products Home"),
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
    frappe.set_user(user if ("@" in user or user == "Administrator") else _u(user))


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


def _rule_refused(doctype, fix, label, results, as_user="Administrator"):
    """Take the first record, change it so a rule must fire, save inside a savepoint, then roll back.
    Passes when the save is refused by a validation (not by a permission error)."""
    row = _first(doctype)
    if not row:
        return _check(results, label, False, "no %s record to test with" % doctype)
    _as(as_user)
    frappe.db.savepoint("persona_rule")
    try:
        d = frappe.get_doc(doctype, row.name)
        fix(d)
        d.save()
        _check(results, label, False, "the change was allowed")
    except frappe.PermissionError as e:
        _check(results, label, False, "permission error, not the rule: %s" % e)
    except Exception as e:
        _check(results, label, True, str(e)[:160])
    finally:
        frappe.db.rollback(save_point="persona_rule")


def _po_window(results):
    names = [f.fieldname for f in frappe.get_meta("Purchase Order").fields if f.fieldname in ("custom_delivery_from", "custom_delivery_to")]
    if len(names) < 2:
        return _check(results, "rule: purchase order delivery window", False, "window fields not found")

    def fix(d):
        d.custom_delivery_from = "2026-12-20"
        d.custom_delivery_to = "2026-12-10"
    _rule_refused("Purchase Order", fix, "rule: delivery window end before start is refused", results)


def _loan_limit(results):
    def fix(d):
        d.amount = 10 ** 10
    _rule_refused("URC Loan Request", fix, "rule: URC loan above three times the unit load is refused", results)


def _masters_hub(results):
    _check(results, "home: CSD Masters Hub exists for the administrator", bool(frappe.db.exists("Workspace", "CSD Masters Hub")), "")


def _loan_chain(results, made):
    """Depot Manager sends a loan to AGM review; AGM Secretariat verifies it to Finance; a loan is refused above the limit."""
    row = _first("URC Loan Request", {"workflow_state": ["in", ["Draft", "Depot Review"]]}, fields=("name", "workflow_state"))
    if not row:
        return _check(results, "flow: loan chain", False, "no draft loan to test with")
    frappe.db.savepoint("persona_loan")
    try:
        _as("depot.manager")
        d = frappe.get_doc("URC Loan Request", row.name)
        if d.workflow_state == "Draft":
            d = _act(d, "Submit for Depot Review")
        d = _act(d, "Send to AGM Review")
        _check(results, "flow: Depot Manager sends the loan to AGM review", d.workflow_state == "AGM Review", d.workflow_state)
        _as("agm.sec")
        d = _act(frappe.get_doc("URC Loan Request", row.name), "Verify and Send to Finance")
        _check(results, "flow: AGM Secretariat verifies and sends the loan to Finance", d.workflow_state == "Finance Approval", d.workflow_state)
    except Exception as e:
        _check(results, "flow: loan chain", False, e)
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback(save_point="persona_loan")


def _boa_minutes(results, made):
    """A BoA meeting cannot move to Minutes Issued without stage, decisions and minutes."""
    row = _first("BoA Meeting", {"workflow_state": "Held"})
    frappe.db.savepoint("persona_boa")
    try:
        if not row:
            d = frappe.get_doc({"doctype": "BoA Meeting", "meeting_date": frappe.utils.today(), "agenda": "Persona test"}).insert(ignore_permissions=True)
            d.db_set("workflow_state", "Held")
            row = frappe._dict(name=d.name)
        _as("boa.member")
        refused, why = _refused(lambda: _act(frappe.get_doc("BoA Meeting", row.name), "Issue Minutes"))
        _check(results, "flow: BoA minutes refused without stage, decisions and minutes", refused, why)
    except Exception as e:
        _check(results, "flow: BoA minutes", False, e)
    finally:
        frappe.set_user("Administrator")
        frappe.db.rollback(save_point="persona_boa")


def _home_widgets(results, made):
    """Every home: each role that can see it must be able to read what its tiles and live lists count."""
    homes = frappe.get_all("Workspace", filters={"public": 1, "title": ["like", "%Home"]}, fields=["name"])
    for h in homes:
        ws = frappe.get_doc("Workspace", h.name)
        roles = [r.role for r in ws.roles]
        if not roles:
            continue
        doctypes = set()
        for c in ws.number_cards:
            dt = frappe.db.get_value("Number Card", c.number_card_name, "document_type")
            if dt:
                doctypes.add(dt)
        for q in ws.get("quick_lists") or []:
            doctypes.add(q.document_type)
        bad = []
        for role in roles:
            for dt in doctypes:
                if dt == "Workflow Action":
                    continue
                if not frappe.db.exists("DocType", dt):
                    bad.append(f"{dt} missing")
                    continue
                has = frappe.db.exists("DocPerm", {"parent": dt, "role": role, "read": 1}) or frappe.db.exists("Custom DocPerm", {"parent": dt, "role": role, "read": 1})
                if not has:
                    bad.append(f"{role} cannot read {dt}")
        _check(results, "home: " + h.name + " tiles and lists are readable by its roles", not bad, "; ".join(bad[:6]))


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
        for flow in (_correction_flow, _reapp_flow, lambda r, m: _po_window(r), lambda r, m: _loan_limit(r), lambda r, m: _masters_hub(r), _loan_chain, _boa_minutes, _home_widgets):
            try:
                flow(results, made)
            except Exception as e:
                _check(results, "flow: " + getattr(flow, "__name__", "step"), False, e)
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
