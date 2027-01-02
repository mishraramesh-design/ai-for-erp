import json

from studio.applier import Applier
from studio.exporter import build
from studio.snapshot import Snapshot
from studio.spec import ChangeSet
from studio.validators import has_errors, validate
from studio.verify import verify_changeset
from tests.fakes import FakeErp
from tests.test_exporter import make

OPS = [
    {"op": "add_custom_field", "doctype": "Supplier", "fieldname": "custom_risk", "label": "Risk", "fieldtype": "Select",
     "options": "Low\nHigh"},
    {"op": "create_notification", "name": "High risk supplier", "doctype": "Supplier", "event": "Save",
     "subject": "Risk {{ doc.supplier_name }}", "message": "<p>{{ doc.supplier_name }} is high risk</p>",
     "condition": "doc.custom_risk == 'High'", "recipients": [{"role": "System Manager"}]},
    {"op": "create_report", "name": "Supplier risk list", "doctype": "Supplier",
     "columns": ["name", "supplier_name", "custom_risk"], "filters": [{"field": "custom_risk", "value": "High"}]},
    {"op": "create_number_card", "label": "High risk suppliers", "doctype": "Supplier",
     "filters": [{"field": "custom_risk", "value": "High"}]},
    {"op": "create_dashboard_chart", "name": "Suppliers by risk", "doctype": "Supplier", "group_by_field": "custom_risk"},
    {"op": "create_html_block", "name": "demo-pilot banner", "html": "<div class='dp'>demo-pilot</div>", "style": ".dp{background:#FFE600;color:#000}"},
    {"op": "create_dashboard", "name": "SRM", "charts": ["Suppliers by risk"], "cards": ["High risk suppliers"]},
    {"op": "create_workspace", "title": "SRM Home", "html_blocks": ["demo-pilot banner"], "cards": ["High risk suppliers"],
     "charts": ["Suppliers by risk"], "shortcuts": [{"label": "Suppliers", "doctype": "Supplier"}]},
]


def codes(ops):
    erp = FakeErp()
    issues = validate(ChangeSet(ops=ops), Snapshot(erp, ttl=0))
    return [i.code for i in issues if i.level == "error"]


def test_valid_recipe_set_has_no_errors():
    assert codes(OPS) == []


def test_unknown_field_role_and_missing_pieces_are_errors():
    bad = [
        {"op": "create_notification", "name": "Bad one", "doctype": "Supplier", "event": "Save", "subject": "s",
         "message": "{{ doc.nope }}", "condition": "doc.zzz == 1", "recipients": [{"role": "No Such Role"}]},
        {"op": "create_notification", "name": "Bad two", "doctype": "Supplier", "event": "Days Before", "subject": "s",
         "message": "m", "recipients": []},
        {"op": "create_report", "name": "Bad report", "doctype": "Supplier", "columns": ["missing_col"]},
        {"op": "create_number_card", "label": "Bad card", "doctype": "Supplier", "function": "Sum", "field": "supplier_name"},
        {"op": "create_dashboard", "name": "Bad dash", "charts": ["ghost"], "cards": []},
    ]
    got = codes(bad)
    for want in ("field_missing", "role_missing", "no_recipients", "date_field", "field_numeric", "chart_missing"):
        assert want in got, (want, got)


def test_apply_verify_undo_and_export(tmp_path):
    ledger, reqs, cs = make(tmp_path, OPS)
    erp = FakeErp()
    snap = Snapshot(erp, ttl=0)
    cs2 = ChangeSet(ops=OPS)
    ok, steps, err = Applier(erp, snap).apply(cs2)
    assert ok, err
    cs2.steps = steps
    assert all(c.status == "pass" for c in verify_changeset(cs2, erp)), [c for c in verify_changeset(cs2, erp) if c.status != "pass"]
    assert Applier(erp, snap).undo(cs2) == []
    assert erp.get_doc("Notification", "High risk supplier") is None
    out = build(ledger, reqs)
    for fx in ("custom_html_block", "workspace", "notification", "report", "number_card", "dashboard_chart", "dashboard"):
        assert any(p.endswith(f"fixtures/{fx}.json") for p in out.files), (fx, sorted(out.files))
    rep = json.loads(next(v for p, v in out.files.items() if p.endswith("fixtures/report.json")))[0]
    assert rep["report_type"] == "Report Builder" and json.loads(rep["json"])["fields"][0] == ["name", "Supplier"]
    hooks = next(v for p, v in out.files.items() if p.endswith("hooks.py"))
    assert hooks.index("'Report'") < hooks.index("'Notification'") < hooks.index("'Dashboard'")


def test_html_block_rejects_scripts():
    got = codes([{"op": "create_html_block", "name": "bad block", "html": "<img src=x onerror=alert(1)>"}])
    assert "html_script" in got


def test_inline_style_tag_in_html_block_is_rejected():
    got = codes([{"op": "create_html_block", "name": "styled", "html": "<style>.a{color:red}</style><div class='a'>x</div>"}])
    assert "html_inline_style" in got


def test_workflow_state_field_is_known_after_a_planned_workflow():
    ops = [{"op": "create_workflow", "name": "Supplier flow", "doctype": "Supplier",
            "states": [{"state": "Draft", "doc_status": 0, "allow_edit": "System Manager"},
                       {"state": "Approved", "doc_status": 0, "allow_edit": "System Manager"}],
            "transitions": [{"state": "Draft", "action": "Approve", "next_state": "Approved", "allowed": "System Manager"}]},
           {"op": "create_report", "name": "By state", "doctype": "Supplier", "columns": ["name", "workflow_state"]}]
    assert "field_missing" not in codes(ops)


def test_normalize_ops_repairs_common_model_slips():
    from studio.spec import LlmProposal, normalize_ops
    raw = [{"create_role": {"role_name": "X Role"}},
           {"type": "Create-Notification", "name": "N one", "doctype": "Supplier", "event": "Value Change", "subject": "s",
            "message": "m", "value_changed": ["disabled"], "recipients": [{"role": "System Manager", "field": None}]},
           {"op": "create_notification", "name": "N two", "doctype": "Supplier", "event": "Days Before", "subject": "s",
            "message": "m", "date_field": "creation", "days": "3", "recipients": [{"role": "System Manager"}]}]
    prop = LlmProposal.model_validate({"ops": normalize_ops(raw)})
    assert [o.op for o in prop.ops] == ["create_role", "create_notification", "create_notification"]
    assert prop.ops[1].value_changed == "disabled" and prop.ops[2].days == 3


def test_administrator_role_cannot_be_granted():
    ops = [{"op": "create_doctype", "name": "Zed Doc", "fields": [{"fieldname": "title", "label": "Title", "fieldtype": "Data"}],
            "permissions": [{"role": "Administrator", "read": True}]}]
    assert "perm_system_role" in codes(ops)


def test_date_defaults_are_normalised_for_frappe():
    from studio.compiler import norm_default
    assert norm_default("Date", "today") == "Today" and norm_default("Date", "Now") == "Today"
    assert norm_default("Datetime", "today") == "Now" and norm_default("Date", "2026-10-21") == "2026-10-21"
    assert norm_default("Date", "next week") is None and norm_default("Data", "today") == "today"


def test_select_default_must_be_one_of_the_options():
    from tests.fakes import FakeErp
    erp = FakeErp()
    snap = Snapshot(erp, ttl=0)
    orig = snap.meta
    snap.meta = lambda dt: ({**(orig(dt) or {}), "fields": (orig(dt) or {}).get("fields", []) + [
        {"fieldname": "naming_series", "fieldtype": "Select", "options": "SUP-.#####", "default": ""}]} if dt == "Supplier" else orig(dt))
    bad = [{"op": "set_property", "doctype": "Supplier", "fieldname": "naming_series", "property": "default", "value": "SUP-.YYYY.-"}]
    assert "select_default" in [i.code for i in validate(ChangeSet(ops=bad), snap) if i.level == "error"]
    good = [{"op": "set_property", "doctype": "Supplier", "fieldname": "naming_series", "property": "options", "value": "SUP-.YYYY.-\nSUP-.#####"},
            {"op": "set_property", "doctype": "Supplier", "fieldname": "naming_series", "property": "default", "value": "SUP-.YYYY.-"}]
    assert "select_default" not in [i.code for i in validate(ChangeSet(ops=good), snap) if i.level == "error"]


def test_web_form_validation_and_name():
    from studio.compiler import web_form_name, web_form_payload
    from studio.spec import OpAdapter
    base = {"op": "create_web_form", "title": "Supplier Risk Form", "route": "supplier-risk", "doctype": "Supplier",
            "fields": [{"fieldname": "supplier_name", "fieldtype": "Data", "reqd": True}], "list_columns": ["supplier_name"]}
    assert codes([base]) == []
    assert web_form_name("Supplier Risk Form") == "supplier-risk-form"
    p = web_form_payload(OpAdapter.validate_python(base))
    assert p["login_required"] == 1 and p["anonymous"] == 0 and p["apply_document_permissions"] == 1
    assert "web_route" in codes([{**base, "route": "Bad Route"}])
    assert "web_title" in codes([{**base, "title": "Bad/Title!"}])
    assert "field_missing" in codes([{**base, "fields": [{"fieldname": "nope", "fieldtype": "Data"}]}])
    assert "web_column" in codes([{**base, "list_columns": ["supplier_group"]}])


def test_broken_table_blocks_plans_unless_rebuilt():
    from studio.erp import ErpError
    erp = FakeErp()
    real = erp.list_docs

    def broken(doctype, fields=None, filters=None, limit=0):
        if doctype == "Supplier":
            raise ErpError(500, "Table 'tabSupplier' doesn't exist")
        return real(doctype, fields, filters, limit)
    erp.list_docs = broken
    snap = Snapshot(erp, ttl=0)
    ops = [{"op": "add_custom_field", "doctype": "Supplier", "fieldname": "custom_x", "label": "X", "fieldtype": "Data"}]
    assert "doctype_broken" in [i.code for i in validate(ChangeSet(ops=ops), snap) if i.level == "error"]


def test_site_facts_listed_in_planner_context():
    from studio.agent import build_context
    erp = FakeErp()
    erp.docs[("Custom Field", "Supplier-custom_a")] = {"name": "Supplier-custom_a", "dt": "Supplier", "fieldname": "custom_a"}
    ctx = build_context("update Supplier records", {}, Snapshot(erp, ttl=0))
    assert "ALREADY BUILT" in ctx and "custom_a" in ctx


def test_web_form_long_text_maps_to_text():
    from studio.compiler import web_form_payload
    from studio.spec import OpAdapter
    op = OpAdapter.validate_python({"op": "create_web_form", "title": "Notes Form", "route": "notes-form", "doctype": "Supplier",
                                    "fields": [{"fieldname": "supplier_name", "fieldtype": "Long Text"}]})
    assert web_form_payload(op)["web_form_fields"][0]["fieldtype"] == "Text"


def test_server_script_format_call_is_rejected():
    got = codes([{"op": "add_server_validation", "name": "fmt", "doctype": "Supplier", "event": "before_save",
                  "script": "if doc.supplier_name == 'x':\n    frappe.throw('Bad {0}'.format(doc.supplier_name))"}])
    assert "py_format" in got


def test_list_view_client_script_and_marker_check():
    ok = codes([{"op": "add_client_script", "doctype": "Supplier", "name": "lv", "view": "List",
                 "script": "frappe.listview_settings['Supplier'] = {onload: function(listview) { listview.page.wrapper.addClass('x'); }};"}])
    assert "js_no_handler" not in ok
    bad = codes([{"op": "add_client_script", "doctype": "Supplier", "name": "lv", "view": "List",
                  "script": "frappe.ui.form.on('Supplier', { <NL> refresh: function(frm) {} <NL> });"}])
    assert "js_no_handler" in bad and "js_line_markers" in bad


def test_set_property_on_a_doctype_created_in_the_same_plan_is_folded_into_its_fields():
    from studio.spec import normalize_ops
    ops = normalize_ops([
        {"op": "create_doctype", "name": "Case", "fields": [{"fieldname": "priority", "label": "Priority", "fieldtype": "Select"},
                                                            {"fieldname": "owner_user", "label": "Owner", "fieldtype": "Link"}], "permissions": []},
        {"op": "set_property", "doctype": "Case", "fieldname": "priority", "property": "options", "value": "Low\nHigh"},
        {"op": "set_property", "doctype": "Case", "fieldname": "priority", "property": "reqd", "value": 1},
        {"op": "set_property", "doctype": "Case", "fieldname": "owner_user", "property": "options", "value": "User"},
        {"op": "set_property", "doctype": "Supplier", "fieldname": "supplier_name", "property": "reqd", "value": 1}])
    assert [o["op"] for o in ops] == ["create_doctype", "set_property"]          # the unrelated one stays
    f = {x["fieldname"]: x for x in ops[0]["fields"]}
    assert f["priority"]["options"] == "Low\nHigh" and f["priority"]["reqd"] is True and f["owner_user"]["options"] == "User"


def test_unknown_extra_keys_on_an_operation_are_dropped_not_fatal():
    from studio.spec import ChangeSet, normalize_ops
    ops = normalize_ops([{"op": "create_notification", "name": "N", "doctype": "Supplier", "event": "Save", "subject": "s", "message": "m",
                          "send_system_notification": True, "recipients": [{"role": "System Manager"}]}])
    assert "send_system_notification" not in ops[0] and ops[0]["name"] == "N"
    ChangeSet(id="x", title="t", ops=ops)   # validates now


def test_custom_prefix_not_required_on_a_doctype_we_own():
    erp = FakeErp()
    erp._put("DocType", "Case", {"name": "Case", "module": "Custom", "istable": 0, "issingle": 0, "custom": 1})
    snap = Snapshot(erp, ttl=0)
    snap.fieldnames = lambda n: {"title"} if n == "Case" else set(Snapshot.fieldnames(snap, n))
    def errs(dt):
        op = {"op": "add_custom_field", "doctype": dt, "fieldname": "days_open", "label": "Days Open", "fieldtype": "Int"}
        return [i.code for i in validate(ChangeSet(ops=[op]), snap) if i.level == "error"]
    assert "custom_prefix" not in errs("Case") and "custom_prefix" in errs("Supplier")


def test_print_format_and_seed_records_validate_and_apply():
    ops = [
        {"op": "create_doctype", "name": "Fee Stage", "module": "Buying", "naming": "hash", "fields": [
            {"fieldname": "stage", "label": "Stage", "fieldtype": "Data", "reqd": 1}]},
        {"op": "seed_records", "doctype": "Fee Stage", "key_field": "stage", "records": [{"stage": "Registration"}, {"stage": "Renewal"}]},
        {"op": "create_print_format", "name": "Fee Receipt", "doctype": "Fee Stage", "html": "<h1>{{ doc.stage }}</h1>"},
    ]
    assert not [c for c in codes(ops) if c.startswith(("seed", "print", "doctype_missing", "html"))]
    assert "print_unsafe" in codes([{"op": "create_print_format", "name": "Bad receipt", "doctype": "Supplier", "html": "<script>x</script>"}])
    assert "seed_field" in codes([{"op": "seed_records", "doctype": "Supplier", "records": [{"nope": 1}]}])


def test_native_poc_mode_lets_integration_requirements_through_triage():
    from studio.triage import triage
    text = "Integrate with the external payment gateway for fee payment"
    assert triage(text)[0] == "out_of_scope"
    assert triage(text, native_poc=True)[0] == "candidate"
    assert triage("Print format for the receipt")[0] == "candidate"


def test_script_and_workflow_names_are_sanitised():
    from studio.spec import normalize_ops
    out = normalize_ops([{"op": "create_workflow", "name": "PD/FD Demand Cycle", "doctype": "Supplier", "states": [], "transitions": []}])
    assert out[0]["name"] == "PD-FD Demand Cycle"


def test_frappe_imports_in_server_scripts_are_rewritten():
    from studio.spec import normalize_ops
    out = normalize_ops([{"op": "add_server_validation", "doctype": "Supplier", "event": "before_save", "name": "x y z",
                          "script": "import frappe\nfrom frappe.utils import getdate, flt as f\nx = getdate(doc.creation)"}])
    assert out[0]["script"] == "getdate = frappe.utils.getdate\nf = frappe.utils.flt\nx = getdate(doc.creation)"


def test_unsupported_chart_timespan_is_mapped_to_a_supported_one():
    from studio.spec import normalize_ops
    f = lambda t: normalize_ops([{"op": "create_dashboard_chart", "name": "c", "doctype": "Supplier", "timespan": t}])[0]["timespan"]
    assert f("Last 6 Months") == "Last Year" and f("Last 30 Days") == "Last Month" and f("Last 7 Days") == "Last Week" and f("Last Year") == "Last Year"


def test_chart_and_card_on_a_child_table_are_rejected():
    ops = [{"op": "create_dashboard_chart", "name": "SO item qty", "doctype": "Sales Order Item", "chart_type": "Count", "date_field": "creation"},
           {"op": "create_number_card", "label": "SO items", "doctype": "Sales Order Item"}]
    c = codes(ops)
    assert "chart_child" in c or "card_child" in c or "doctype_missing" in c


def test_notification_on_a_system_doctype_is_rejected():
    bad = {"op": "create_notification", "name": "Loop alert", "doctype": "Notification", "event": "New", "subject": "x",
           "message": "y", "recipients": [{"role": "System Manager"}]}
    assert "notify_system" in codes([bad])


def test_scheduled_job_and_filter_normalisation():
    from studio.spec import normalize_ops
    job = {"op": "create_scheduled_job", "name": "SCM revoke expired credit", "frequency": "Daily",
           "script": "for r in frappe.get_all('Customer', fields=['name']):\n    frappe.db.set_value('Customer', r.name, 'custom_temporary_qd_credit', 0)"}
    assert not [c for c in codes([job]) if c.startswith(("job", "cron", "script"))]
    assert "job_uses_doc" in codes([{**job, "script": "x = doc.name"}])
    assert "cron_format" in codes([{**job, "frequency": "Cron", "cron": "daily"}])
    out = normalize_ops([{"op": "create_number_card", "label": "L", "doctype": "Supplier", "filters": {"custom_suspended": 1}}])
    assert out[0]["filters"] == [{"field": "custom_suspended", "value": 1}]


def test_seed_update_existing_skips_required_check():
    from studio.spec import SeedRecords
    op = SeedRecords(doctype="Note", records=[{"name": "x", "public": 1}], key_field="name", update_existing=True)
    assert op.update_existing is True


def test_seed_cancel_and_direct_set_value_on_existing_documents():
    erp = FakeErp()
    erp._put("Journal Entry", "JV-1", {"name": "JV-1", "docstatus": 1})
    erp._put("Depreciation Schedule", "row1", {"name": "row1", "journal_entry": None})
    cs = ChangeSet(ops=[
        {"op": "seed_records", "doctype": "Journal Entry", "key_field": "name", "update_existing": True, "records": [{"name": "JV-1", "docstatus": 2}]},
        {"op": "seed_records", "doctype": "Depreciation Schedule", "key_field": "name", "update_existing": True, "set_value": True,
         "records": [{"name": "row1", "journal_entry": "JV-2"}]},
    ])
    Applier(erp, Snapshot(erp, ttl=0)).apply(cs)
    assert ("frappe.client.cancel", {"doctype": "Journal Entry", "name": "JV-1"}) in erp.calls
    assert erp.docs[("Depreciation Schedule", "row1")]["journal_entry"] == "JV-2"


def test_docstatus_2_only_with_update_existing_by_name():
    bad = [{"op": "seed_records", "doctype": "Supplier", "records": [{"docstatus": 2}]}]
    assert "seed_docstatus" in codes(bad)


def test_demo_data_sets_are_valid_ops_and_ordered():
    from studio.demodata import sets, text_for, count
    from studio.spec import normalize_ops, OpAdapter
    import re, json
    ss = sets()
    assert [s["id"] for s in ss][:3] == ["item_groups", "items", "warehouses"] and sum(count(s) for s in ss) == 77
    for s in ss:
        m = re.search(r"\[\[studio-ops\]\](.*)\[\[/studio-ops\]\]", text_for(s))
        for o in normalize_ops(json.loads(m.group(1))):
            assert OpAdapter.validate_python(o).op == "seed_records" and o["key_field"]


def test_track_changes_doctype_level_property():
    from studio.compiler import property_setter_payload
    from studio.spec import OpAdapter
    op = {"op": "set_property", "doctype": "Supplier", "property": "track_changes", "value": True}
    assert codes([op]) == []
    p = property_setter_payload(OpAdapter.validate_python(op))
    assert p["doctype_or_field"] == "DocType" and p["property"] == "track_changes" and p["value"] == "1" and p["property_type"] == "Check"


def test_verify_doctype_level_check_property_accepts_true():
    from studio.compiler import property_value
    from studio.spec import OpAdapter
    for v in (True, 1, "1"):
        op = OpAdapter.validate_python({"op": "set_property", "doctype": "Supplier", "property": "track_changes", "value": v})
        assert property_value(op) == "1"


def test_query_report_sql_guard_and_payload():
    from studio.validators import check_report_sql
    from studio.compiler import query_report_payload
    from studio.spec import OpAdapter
    good = 'SELECT `tabSales Invoice`.name AS "Invoice:Link/Sales Invoice:140", SUM(grand_total) AS "Total:Currency:120" FROM `tabSales Invoice` WHERE docstatus = 1 GROUP BY name'
    assert check_report_sql(good) == []
    for bad in ("DELETE FROM `tabSales Invoice`", "SELECT 1; DROP TABLE x", "SELECT name FROM `tabUser`", "SELECT sleep(5)", "SELECT 1 -- x", "UPDATE x SET a=1"):
        assert check_report_sql(bad), bad
    op = OpAdapter.validate_python({"op": "create_query_report", "name": "Test Q", "doctype": "Sales Invoice", "query": good + ";", "roles": ["Accounts Manager"]})
    p = query_report_payload(op)
    assert p["report_type"] == "Query Report" and not p["query"].endswith(";") and p["roles"] == [{"role": "Accounts Manager"}]


def test_query_report_filters_payload_and_validation():
    from studio.compiler import query_report_payload
    from studio.spec import OpAdapter
    op = OpAdapter.validate_python({"op": "create_query_report", "name": "What If", "doctype": "Sales Invoice",
        "filters": [{"fieldname": "delay_days", "label": "Delay (days)", "fieldtype": "Int", "default": "0"}],
        "query": 'SELECT name AS "Invoice:Link/Sales Invoice:140" FROM `tabSales Invoice` WHERE DATEDIFF(CURDATE(), due_date) > %(delay_days)s'})
    p = query_report_payload(op)
    assert p["filters"][0]["fieldname"] == "delay_days" and p["filters"][0]["mandatory"] == 0
    assert codes([op.model_dump()]) == [] or "report_filter_unused" not in codes([op.model_dump()])


def test_query_report_with_filters_passes_full_validation():
    ops = [{"op": "create_query_report", "name": "What If Cash", "doctype": "Supplier",
            "filters": [{"fieldname": "delay_days", "label": "Delay", "fieldtype": "Int", "default": "0"}],
            "query": 'SELECT name AS "Entry:Link/Payment Entry:140" FROM `tabSupplier` WHERE docstatus = 0 AND %(delay_days)s >= 0'}]
    assert codes(ops) == []


def test_query_report_optional_filter_without_default_is_refused():
    ops = [{"op": "create_query_report", "name": "Optional Filter", "doctype": "Supplier",
            "filters": [{"fieldname": "supplier_id", "label": "Supplier", "fieldtype": "Data"}],
            "query": 'SELECT name AS "Supplier:Link/Supplier:140" FROM `tabSupplier` WHERE name = %(supplier_id)s'}]
    assert "report_filter_optional" in codes(ops)
    ops[0]["filters"][0]["default"] = "ALL"
    assert "report_filter_optional" not in codes(ops)


def test_percent_is_not_a_report_filter_type():
    from pydantic import ValidationError
    from studio.spec import OpAdapter
    import pytest
    with pytest.raises(ValidationError):
        OpAdapter.validate_python({"op": "create_query_report", "name": "P", "doctype": "Supplier",
                                   "filters": [{"fieldname": "pct", "label": "P", "fieldtype": "Percent"}], "query": "SELECT 1"})


def test_seed_may_use_a_field_added_earlier_in_the_same_change_set():
    ops = [{"op": "add_custom_field", "doctype": "Supplier", "fieldname": "custom_risk", "label": "Risk", "fieldtype": "Data"},
           {"op": "seed_records", "doctype": "Supplier", "key_field": "name", "update_existing": True,
            "records": [{"name": "Acme", "custom_risk": "High"}]}]
    assert "seed_field" not in codes(ops)


def test_context_includes_doctypes_linked_from_named_doctype():
    """A requirement that names Purchase Order must also show the fields of the Supplier it links to, even when Supplier is not named."""
    from studio.agent import build_context
    ctx = build_context("limit the value of every Purchase Order", {}, Snapshot(FakeErp(), ttl=0))
    fields = ctx.split("DOCTYPE FIELDS")[1].split("CUSTOM DOCTYPES")[0]
    assert "Purchase Order" in fields and "Supplier" in fields and "supplier_name" in fields


def test_api_event_builds_an_api_server_script_and_needs_a_person():
    from studio.compiler import server_script_payload
    from studio.spec import OpAdapter, risk_of
    op = OpAdapter.validate_python({"op": "add_server_validation", "doctype": "Fund Requisition", "event": "api", "name": "Fund Requisition Balance",
                                    "script": "frappe.response['message'] = 1"})
    p = server_script_payload(op)
    assert p["script_type"] == "API" and p["api_method"] == "fund_requisition_balance" and p["allow_guest"] == 0
    assert risk_of([op]) == "high"


def test_web_form_field_description_reaches_the_web_form():
    from studio.compiler import web_form_payload
    from studio.spec import OpAdapter
    op = OpAdapter.validate_python({"op": "create_web_form", "title": "Notes Form", "route": "notes-form", "doctype": "Supplier",
                                    "fields": [{"fieldname": "supplier_name", "fieldtype": "Data", "description": "Example: Alpha Potter Pvt Ltd"}]})
    assert web_form_payload(op)["web_form_fields"][0]["description"] == "Example: Alpha Potter Pvt Ltd"


def test_restorable_strips_child_row_identity():
    from studio.applier import restorable
    before = {"title": "Form", "web_form_fields": [{"name": "abc", "parent": "Form", "idx": 1, "fieldname": "gstin", "label": "GSTIN"}]}
    out = restorable(before)
    assert out["title"] == "Form"
    assert out["web_form_fields"] == [{"idx": 1, "fieldname": "gstin", "label": "GSTIN"}]
    assert restorable({}) == {}
