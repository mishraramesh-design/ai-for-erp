import os, tempfile
import pytest
from studio.applier import Applier
from studio.ledger import Ledger
from studio.patterns import PatternStore, promote
from studio.router import route
from studio.snapshot import Snapshot
from studio.spec import ChangeSet, OpAdapter
from studio.validators import has_errors, order_ops, validate
from tests.fakes import FakeErp


@pytest.fixture
def env():
    erp = FakeErp()
    snap = Snapshot(erp, ttl=0)
    d = tempfile.mkdtemp()
    return erp, snap, PatternStore(os.path.join(d, "p")), Ledger(os.path.join(d, "l"))


def mk(ops, **kw):
    return ChangeSet(ops=[OpAdapter.validate_python(o) for o in ops], **kw)


def codes(cs, snap):
    return {i.code for i in validate(cs, snap)}


def apply_ok(erp, snap, cs):
    ordered, _ = order_ops(cs.ops); cs.ops = ordered
    assert not has_errors(validate(cs, snap)), [i.message for i in validate(cs, snap)]
    ok, steps, err = Applier(erp, snap).apply(cs)
    assert ok, err
    cs.steps, cs.status = steps, "applied"
    return cs


# ---------------------------------------------------------------- router
def test_rule_adds_field_without_llm(env):
    erp, snap, pats, _ = env
    r = route('Add a mandatory dropdown field "Region" on Sales Order with options North, South', {}, snap, pats, None)
    assert r.kind == "rule" and r.changeset.source == "rule"
    op = r.changeset.ops[0]
    assert op.op == "add_custom_field" and op.doctype == "Sales Order" and op.reqd and op.fieldtype == "Select"
    assert op.fieldname.startswith("custom_")


def test_rule_uses_page_context(env):
    erp, snap, pats, _ = env
    r = route('Add a date field "Review Date"', {"doctype": "Customer"}, snap, pats, None)
    assert r.kind == "rule" and r.changeset.ops[0].doctype == "Customer" and r.changeset.ops[0].fieldtype == "Date"


def test_make_property_rule(env):
    erp, snap, pats, _ = env
    r = route("Make delivery date mandatory on Sales Order", {}, snap, pats, None)
    assert r.kind == "rule" and r.changeset.ops[0].property == "reqd" and r.changeset.ops[0].fieldname == "delivery_date"


def test_lookup_fields(env):
    erp, snap, pats, _ = env
    r = route("what fields does Customer have", {}, snap, pats, None)
    assert r.kind == "lookup" and "credit_limit" in r.reply


def test_unknown_goes_to_llm(env):
    erp, snap, pats, _ = env
    assert route("Block a sales order if the customer exceeded credit by 10%", {"doctype": "Sales Order"}, snap, pats, None).kind == "llm"


def test_replicate_last_change(env):
    erp, snap, pats, _ = env
    cs = apply_ok(erp, snap, mk([{"op": "add_custom_field", "doctype": "Sales Order", "fieldname": "custom_region", "label": "Region", "fieldtype": "Data"}]))
    r = route("do the same for Purchase Order", {}, snap, pats, cs)
    assert r.kind == "replicate" and r.changeset.ops[0].doctype == "Purchase Order"


# ---------------------------------------------------------------- validators
def test_validator_rejects_invented_things(env):
    erp, snap, *_ = env
    cs = mk([{"op": "add_custom_field", "doctype": "Nope DocType", "fieldname": "custom_x", "label": "X", "fieldtype": "Data"}])
    assert has_errors(validate(cs, snap))
    cs = mk([{"op": "add_custom_field", "doctype": "Sales Order", "fieldname": "x_no_prefix", "label": "X", "fieldtype": "Data"}])
    assert has_errors(validate(cs, snap))
    cs = mk([{"op": "add_permission", "doctype": "Sales Order", "role": "Ghost Role"}])
    assert has_errors(validate(cs, snap))
    cs = mk([{"op": "set_setting", "doctype": "User", "field": "x", "value": 1}])
    assert has_errors(validate(cs, snap))


def test_system_settings_are_limited_and_high_risk(env):
    erp, snap, *_ = env
    bad = mk([{"op": "set_setting", "doctype": "System Settings", "field": "enable_scheduler", "value": 0}])
    assert any(i.code == "setting_field_not_allowed" for i in validate(bad, snap))
    low = mk([{"op": "set_setting", "doctype": "System Settings", "field": "allow_consecutive_login_attempts", "value": 0}])
    assert any(i.code == "setting_range" for i in validate(low, snap))
    ok = mk([{"op": "set_setting", "doctype": "System Settings", "field": "session_expiry", "value": "02:00"}])
    assert ok.risk() == "high"
    assert not any(i.code in ("setting_not_allowed", "setting_field_not_allowed") for i in validate(ok, snap))


def test_server_script_checks(env):
    erp, snap, *_ = env
    bad = mk([{"op": "add_server_validation", "doctype": "Sales Order", "name": "bad import", "script": "import os\nos.system('ls')"}])
    assert has_errors(validate(bad, snap))
    bad2 = mk([{"op": "add_server_validation", "doctype": "Sales Order", "name": "bad field ref", "script": "if doc.not_a_field > 1:\n    frappe.throw('x')"}])
    assert has_errors(validate(bad2, snap))
    good = mk([{"op": "add_server_validation", "doctype": "Sales Order", "name": "cap", "script": "LIMIT = 100\nif doc.grand_total > LIMIT:\n    frappe.throw('too big')"}])
    assert not has_errors(validate(good, snap)), [i.message for i in validate(good, snap)]


def test_permission_query_script(env):
    erp, snap, *_ = env
    from studio.compiler import server_script_payload
    src = "conditions = ''\nif 'URC Demand User' in frappe.get_roles(user):\n    conditions = '1=0'"
    ok = mk([{"op": "add_server_validation", "doctype": "Sales Order", "event": "permission_query", "name": "urc rows", "script": src}])
    assert ok.risk() == "high"
    assert not has_errors(validate(ok, snap)), [i.message for i in validate(ok, snap)]
    p = server_script_payload(ok.ops[0])
    assert p["script_type"] == "Permission Query" and "doctype_event" not in p
    bad = mk([{"op": "add_server_validation", "doctype": "Sales Order", "event": "permission_query", "name": "no cond", "script": "x = 1"}])
    assert any(i.code == "permission_query_conditions" for i in validate(bad, snap))


def test_client_script_denylist(env):
    erp, snap, *_ = env
    bad = mk([{"op": "add_client_script", "doctype": "Sales Order", "name": "bad fetch", "script": "frappe.ui.form.on('Sales Order', {refresh(f){ fetch('http://evil') }})"}])
    assert has_errors(validate(bad, snap))
    good = mk([{"op": "add_client_script", "doctype": "Sales Order", "name": "po number mandatory", "script": "frappe.ui.form.on('Sales Order', {refresh(frm){ frm.set_df_property('po_no','reqd',1) }})"}])
    assert not has_errors(validate(good, snap)), [i.message for i in validate(good, snap)]


def test_order_ops_dependencies(env):
    erp, snap, *_ = env
    ops = [
        {"op": "create_doctype", "name": "Vendor Visit", "fields": [{"fieldname": "supplier", "label": "Supplier", "fieldtype": "Link", "options": "Supplier"}],
         "permissions": [{"role": "Visit Officer", "write": True, "create": True}]},
        {"op": "create_role", "role_name": "Visit Officer"},
    ]
    cs = mk(ops)
    ordered, cyc = order_ops(cs.ops)
    assert [o.op for o in ordered] == ["create_role", "create_doctype"] and not cyc
    cs.ops = ordered
    assert not has_errors(validate(cs, snap)), [i.message for i in validate(cs, snap)]
    # permissions added separately on a brand-new doctype are refused (they would replace the standard ones)
    bad = mk([ops[0] | {"permissions": [{"role": "Stock Manager"}]}, {"op": "add_permission", "doctype": "Vendor Visit", "role": "Stock Manager"}])
    bad.ops, _ = order_ops(bad.ops)
    assert "perm_on_new_doctype" in codes(bad, snap)


def test_workflow_validation(env):
    erp, snap, *_ = env
    wf = {"op": "create_workflow", "name": "SO Approval", "doctype": "Sales Order",
          "states": [{"state": "Draft", "doc_status": 0, "allow_edit": "Sales User"},
                     {"state": "Pending", "doc_status": 0, "allow_edit": "Sales Manager"},
                     {"state": "Approved", "doc_status": 1, "allow_edit": "Sales Manager"}],
          "transitions": [{"state": "Draft", "action": "Request Approval", "next_state": "Pending", "allowed": "Sales User"},
                          {"state": "Pending", "action": "Approve", "next_state": "Approved", "allowed": "Sales Manager"}]}
    cs = mk([wf])
    assert not has_errors(validate(cs, snap)), [i.message for i in validate(cs, snap)]
    assert cs.risk() == "high"
    bad = dict(wf, transitions=[{"state": "Draft", "action": "Go", "next_state": "Nowhere", "allowed": "Sales User"}])
    assert has_errors(validate(mk([bad]), snap))
    bad2 = dict(wf, states=[dict(wf["states"][0], doc_status=1)] + wf["states"][1:])
    assert has_errors(validate(mk([bad2]), snap))
    bad3 = dict(wf, doctype="Customer")  # Customer is not submittable but has a submitted state
    assert has_errors(validate(mk([bad3]), snap))


# ---------------------------------------------------------------- applier
def test_apply_and_undo_full_cycle(env):
    erp, snap, *_ = env
    ops = [
        {"op": "create_role", "role_name": "Credit Controller"},
        {"op": "add_custom_field", "doctype": "Customer", "fieldname": "custom_risk", "label": "Risk Class", "fieldtype": "Select", "options": "Low\nHigh"},
        {"op": "set_property", "doctype": "Sales Order", "fieldname": "delivery_date", "property": "reqd", "value": True},
        {"op": "set_setting", "doctype": "Selling Settings", "field": "allow_multiple_items", "value": 1},
        {"op": "add_permission", "doctype": "Customer", "role": "Credit Controller", "read": True, "write": True},
    ]
    cs = apply_ok(erp, snap, mk(ops))
    assert ("Custom Field", "Customer-custom_risk") in erp.docs and ("Role", "Credit Controller") in erp.docs
    assert erp.docs[("Selling Settings", "Selling Settings")]["allow_multiple_items"] == 1
    assert erp.perms and erp.perms[0][3].get("write") == 1
    assert Applier(erp, snap).undo(cs) == []
    assert ("Custom Field", "Customer-custom_risk") not in erp.docs and ("Role", "Credit Controller") not in erp.docs
    assert erp.docs[("Selling Settings", "Selling Settings")].get("allow_multiple_items") in (None, "", 0)
    assert not erp.perms
    assert not [k for k in erp.docs if k[0] == "Property Setter"]


def test_apply_failure_rolls_back_everything(env):
    erp, snap, *_ = env
    erp.fail_on = {"Property Setter"}
    cs = mk([{"op": "add_custom_field", "doctype": "Customer", "fieldname": "custom_a", "label": "A", "fieldtype": "Data"},
             {"op": "set_property", "doctype": "Sales Order", "fieldname": "delivery_date", "property": "reqd", "value": True}])
    ok, steps, err = Applier(erp, snap).apply(cs)
    assert not ok and "rolled back" in err
    assert ("Custom Field", "Customer-custom_a") not in erp.docs


def test_create_doctype_and_workflow_apply(env):
    erp, snap, *_ = env
    cs = apply_ok(erp, snap, mk([
        {"op": "create_doctype", "name": "Vendor Visit", "naming": "series", "fields": [
            {"fieldname": "supplier", "label": "Supplier", "fieldtype": "Link", "options": "Supplier", "reqd": True},
            {"fieldname": "visit_date", "label": "Visit Date", "fieldtype": "Date"}],
         "permissions": [{"role": "Stock Manager", "write": True, "create": True}]}]))
    d = erp.docs[("DocType", "Vendor Visit")]
    assert d["custom"] == 1 and d["autoname"] == "naming_series:" and d["fields"][0]["fieldname"] == "naming_series"
    wf = apply_ok(erp, snap, mk([{"op": "create_workflow", "name": "SO Approval", "doctype": "Sales Order",
        "states": [{"state": "Draft", "doc_status": 0, "allow_edit": "Sales User"}, {"state": "Approved", "doc_status": 1, "allow_edit": "Sales Manager"}],
        "transitions": [{"state": "Draft", "action": "Approve", "next_state": "Approved", "allowed": "Sales Manager"}]}]))
    assert ("Workflow", "SO Approval") in erp.docs and ("Workflow State", "Approved") in erp.docs
    Applier(erp, snap).undo(wf)
    assert ("Workflow", "SO Approval") not in erp.docs and ("Workflow State", "Approved") not in erp.docs


def test_workflow_rebuild_replaces_existing_and_undo_restores(env):
    erp, snap, *_ = env
    base = {"op": "create_workflow", "name": "SO Approval", "doctype": "Sales Order",
            "states": [{"state": "Draft", "doc_status": 0, "allow_edit": "Sales User"},
                       {"state": "Approved", "doc_status": 1, "allow_edit": "Sales Manager"}],
            "transitions": [{"state": "Draft", "action": "Approve", "next_state": "Approved", "allowed": "Sales Manager"}]}
    apply_ok(erp, snap, mk([base]))
    snap.active_workflow = lambda dt: "SO Approval"  # the fake ERP does not filter list_docs
    again = mk([dict(base)])
    assert "workflow_exists" in codes(again, snap)  # same name without rebuild is refused
    other = mk([dict(base, name="SO Approval v2")])
    assert "workflow_active_exists" in codes(other, snap)  # a second active workflow is still refused
    new = dict(base, rebuild=True, transitions=base["transitions"] + [
        {"state": "Draft", "action": "Approve (Store)", "next_state": "Approved", "allowed": "Stock Manager"}])
    cs = mk([new])
    assert not has_errors(validate(cs, snap)) and "workflow_rebuild" in codes(cs, snap)
    ok, steps, err = Applier(erp, snap).apply(cs)
    assert ok, err
    assert len(erp.docs[("Workflow", "SO Approval")]["transitions"]) == 2
    cs.steps, cs.status = steps, "applied"
    Applier(erp, snap).undo(cs)
    assert len(erp.docs[("Workflow", "SO Approval")]["transitions"]) == 1


# ---------------------------------------------------------------- patterns
def test_promote_and_reuse_pattern(env):
    erp, snap, pats, _ = env
    script = "LIMIT_PCT = 10\nif doc.grand_total > LIMIT_PCT:\n    frappe.throw('limit')"
    cs = apply_ok(erp, snap, mk([{"op": "add_server_validation", "doctype": "Sales Order", "name": "credit guard", "script": script}],
                                 intent="Block sales order when total exceeds limit 10"))
    p = promote(cs, "Total limit guard", snap.roles())
    pats.save(p)
    assert any(x.name == "LIMIT_PCT" for x in p.params)
    r = route("Block purchase order when total exceeds limit 25", {"doctype": "Purchase Order"}, snap, pats, None)
    assert r.kind == "pattern", r.kind
    assert r.changeset.ops[0].doctype == "Purchase Order" and "LIMIT_PCT = 25" in r.changeset.ops[0].script


def test_openai_empty_answer_on_length_retries_with_bigger_budget(monkeypatch):
    from studio import llm

    calls = []

    class R:
        def __init__(self, content, reason):
            self._d = {"choices": [{"message": {"content": content}, "finish_reason": reason}], "usage": {}}

        def json(self):
            return self._d

    def fake_post(url, headers, body, timeout, retry_codes=()):
        calls.append(body["max_completion_tokens"])
        return R("" if len(calls) == 1 else '{"ok": 1}', "length" if len(calls) == 1 else "stop")

    monkeypatch.setattr(llm, "_post", fake_post)
    out, _ = llm.call_provider("openai", "", "k", "gpt-5", "s", "u")
    assert out == {"ok": 1} and calls[1] == calls[0] * 2


def test_desk_theme_css_is_a_settable_single(env):
    erp, snap, *_ = env
    css = ".navbar{background:#0b0b0c}"
    cs = apply_ok(erp, snap, mk([{"op": "set_setting", "doctype": "CSD Desk Theme", "field": "enabled", "value": 1},
                                  {"op": "set_setting", "doctype": "CSD Desk Theme", "field": "css", "value": css}]))
    assert erp.docs[("CSD Desk Theme", "CSD Desk Theme")]["css"] == css
    assert Applier(erp, snap).undo(cs) == []


def test_single_doctype_is_not_reported_as_missing_table(env):
    erp, snap, *_ = env

    class Boom(Exception):
        status = 500

    orig = erp.list_docs

    def list_docs(doctype, *a, **k):
        if doctype == "Selling Settings":  # a real Single DocType has no table: listing rows fails with a server error
            raise Boom()
        return orig(doctype, *a, **k)

    erp.list_docs = list_docs
    assert snap.table_ok("Selling Settings")
    cs = mk([{"op": "set_setting", "doctype": "Selling Settings", "field": "allow_multiple_items", "value": 1}])
    assert "doctype_broken" not in codes(cs, snap)


def test_verify_health_probe_reads_single_doctype_instead_of_listing():
    from studio.verify import _is_single

    class E:
        def __init__(self, single): self.single = single
        def get_doc(self, dt, name): return {"issingle": 1 if self.single else 0}
    assert _is_single(E(True), "Bank Reconciliation Tool") is True
    assert _is_single(E(False), "Supplier") is False

    class Boom:
        def get_doc(self, dt, name): raise RuntimeError("down")
    assert _is_single(Boom(), "X") is False


def test_pocvideo_needs_password_then_runs_and_publishes_video(tmp_path):
    import sys, time
    from studio.pocvideo import PocVideo, PocVideoError
    from studio.vault import Vault
    v = Vault(tmp_path, "k")
    cmd = [sys.executable, "-c", "import os;open(os.environ['POC_FINAL'],'wb').write(b'mp4data');print('done')"]
    pv = PocVideo(tmp_path, v, cmd=cmd)
    assert pv.status()["state"] == "idle" and not pv.password_set()
    try:
        pv.start("http://x", "adm")
        raise AssertionError("start must refuse without a saved password")
    except PocVideoError:
        pass
    pv.set_password("pw123")
    assert pv.password_set() and "pw123" not in (tmp_path / "settings.json").read_text()
    pv.start("http://x", "adm")
    for _ in range(50):
        if pv.status()["state"] != "running":
            break
        time.sleep(0.1)
    st = pv.status()
    assert st["state"] == "done" and st["video_ready"] and st["video_bytes"] == 7
    assert any("done" in line for line in st["log"])


def test_pocvideo_reports_failure_when_recorder_fails(tmp_path):
    import sys, time
    from studio.pocvideo import PocVideo
    from studio.vault import Vault
    v = Vault(tmp_path, "k")
    pv = PocVideo(tmp_path, v, cmd=[sys.executable, "-c", "import sys;sys.exit(3)"])
    pv.set_password("pw")
    pv.start("http://x", "")
    for _ in range(50):
        if pv.status()["state"] != "running":
            break
        time.sleep(0.1)
    assert pv.status()["state"] == "failed" and not pv.status()["video_ready"]


def test_models_available_lists_ids_and_flags_retired(tmp_path, monkeypatch):
    from studio.models import ConfigStore, Router, UsageLog
    import io, json, urllib.request
    store = ConfigStore(tmp_path / "m.json")
    c = store.get().model_copy(deep=True)
    from studio.models import Provider
    c.providers = [Provider(id="main", name="m", kind="openai", base_url="https://x.test/v1", api_key="k")]
    store.update(c.model_dump(mode="json"))
    r = Router(store, UsageLog(tmp_path / "u.jsonl"))
    class Resp(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): return False
    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=0: Resp(json.dumps({"data": [{"id": "b-model"}, {"id": "a-model"}]}).encode()))
    out = r.available("main")
    assert out == {"ok": True, "models": ["a-model", "b-model"]}
    assert Router(ConfigStore(tmp_path / "none.json"), UsageLog(tmp_path / "u2.jsonl")).available("main")["ok"] is False


def test_explicit_ops_are_planned_without_a_model(env):
    from types import SimpleNamespace
    from studio import agent as agents
    erp, snap, *_ = env
    r = SimpleNamespace(id=7, text='Make a role. [[studio-ops]][{"op":"create_role","role_name":"Fund Controller"}][[/studio-ops]]')
    assert agents.explicit_ops("no block") is None
    assert agents.explicit_ops("[[studio-ops]]not json[[/studio-ops]]")[1]
    res = agents.plan_batch([r], snap, llm=None, created_by="t", session_id="s")  # llm=None: a model call would crash
    assert res.changeset.source == "explicit" and res.changeset.requirement_ids == [7] and res.llm_calls == 0
    assert [o.op for o in res.changeset.ops] == ["create_role"]
    bad = SimpleNamespace(id=8, text='x [[studio-ops]][{"op":"create_role"}][[/studio-ops]]')
    out = agents.plan_batch([bad], snap, llm=None)
    assert out.changeset is None and "role_name" in out.reply


def test_exact_permission_switches_unlisted_rights_off():
    from studio.spec import AddPermission
    from studio.exporter import _apply_module
    op = AddPermission(doctype="PRGO", role="IFA", read=True, write=True, exact=True)
    assert op.exact and not op.create
    src = _apply_module([{"doctype": "PRGO", "role": "IFA", "permlevel": 0,
                          "rights": ["read", "write"], "off": ["create", "delete"]}], [])
    assert "'off'" in src and "right, 0" in src


def test_public_web_form_is_open_create_only():
    from studio.compiler import web_form_payload
    from studio.spec import CreateWebForm
    base = dict(title="Register", route="register-here", doctype="Supplier",
                fields=[{"fieldname": "supplier_name", "fieldtype": "Data", "label": "Name", "reqd": True}])
    closed = web_form_payload(CreateWebForm(**base))
    opened = web_form_payload(CreateWebForm(**base, public=True))
    assert closed["login_required"] == 1 and closed["allow_edit"] == 1
    assert opened["login_required"] == 0 and opened["allow_edit"] == 0 and opened["show_list"] == 0


def test_create_role_access_flags():
    from studio.spec import CreateRole
    default = CreateRole(role_name="Normal Role")
    assert default.desk_access and not default.two_factor_auth
    portal = CreateRole(role_name="Portal Role", desk_access=False, two_factor_auth=True)
    assert not portal.desk_access and portal.two_factor_auth


def test_create_role_home_page_and_file_extension_setting():
    from studio.spec import CreateRole
    from studio.validators import SETTING_FIELDS_ONLY
    assert CreateRole(role_name="X", home_page="/supplier-home").home_page == "/supplier-home"
    assert CreateRole(role_name="Y").home_page is None
    assert "allowed_file_extensions" in SETTING_FIELDS_ONLY["System Settings"]


def test_pocvideo_script_is_validated_and_stored(tmp_path):
    import json
    from studio.pocvideo import PocVideo, PocVideoError
    from studio.pocvideo_script import ScriptError, load_default, validate
    from studio.vault import Vault
    d = load_default()
    assert len(d["chapters"]) >= 14 and any(c["phone"] for c in d["chapters"])
    text = json.dumps(d)
    for banned in ("HTTPS", "stand-in", "Stand-in", "sandbox"):
        assert banned not in text
    ok = {"chapters": [{"persona": "csk", "title": "A", "steps": [{"path": "/app/home"}]}]}
    assert validate(ok)["chapters"][0]["steps"][0]["hold"] == 5.0
    for bad in ({}, {"chapters": []}, {"chapters": [{"persona": "Bad User", "title": "A", "steps": [{"path": "/x"}]}]},
                {"chapters": [{"persona": "csk", "title": "A", "steps": [{"path": "http://evil.example/"}]}]},
                {"chapters": [{"persona": "csk", "title": "A", "steps": [{"path": "//evil.example"}]}]},
                {"chapters": [{"persona": "csk", "title": "A", "steps": [{"path": "/x", "hold": 99}]}]},
                {"chapters": [{"persona": "csk", "title": "A", "steps": [{"path": "/x", "tags": [{"selector": "a"}]}]}]}):
        try:
            validate(bad)
            raise AssertionError(f"accepted {bad}")
        except ScriptError:
            pass
    pv = PocVideo(tmp_path, Vault(tmp_path, "k"))
    assert not pv.status()["script_custom"] and pv.status()["chapters"] == len(d["chapters"])
    pv.set_script(json.dumps(ok))
    assert pv.status()["script_custom"] and pv.status()["chapters"] == 1
    try:
        pv.set_script("{not json")
        raise AssertionError("accepted broken json")
    except PocVideoError:
        pass
    assert pv.status()["chapters"] == 1
    pv.reset_script()
    assert not pv.status()["script_custom"]


def test_set_property_on_custom_doctype_changes_the_field_itself(env):
    erp, snap, pats, _ = env
    erp._put("DocType", "Cash Thing", {"name": "Cash Thing", "module": "Custom", "custom": 1, "istable": 0, "issingle": 0,
             "fields": [{"fieldname": "category", "fieldtype": "Select", "options": "A\nB"}]})
    snap.invalidate()
    cs = mk([{"op": "set_property", "doctype": "Cash Thing", "fieldname": "category", "property": "options", "value": "A\nB\nC"}])
    ok, steps, err = Applier(erp, snap).apply(cs)
    assert ok, err
    assert erp.get_doc("DocType", "Cash Thing")["fields"][0]["options"] == "A\nB\nC"
    cs.steps = steps
    assert Applier(erp, snap).undo(cs) == []
    assert erp.get_doc("DocType", "Cash Thing")["fields"][0]["options"] == "A\nB"


def test_set_property_on_a_custom_field_changes_the_custom_field_itself(env):
    erp, snap, pats, _ = env
    erp._put("Custom Field", "Supplier-custom_pan", {"name": "Supplier-custom_pan", "dt": "Supplier", "fieldname": "custom_pan", "unique": 0})
    snap.invalidate()
    cs = mk([{"op": "set_property", "doctype": "Supplier", "fieldname": "custom_pan", "property": "unique", "value": 1}])
    ok, steps, err = Applier(erp, snap).apply(cs)
    assert ok, err
    assert erp.get_doc("Custom Field", "Supplier-custom_pan")["unique"] in (1, "1")
    cs.steps = steps
    assert Applier(erp, snap).undo(cs) == []
    assert erp.get_doc("Custom Field", "Supplier-custom_pan")["unique"] == 0
