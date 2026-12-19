import sys
import types


def _stub_frappe(enabled=True, form=None):
    frappe = types.ModuleType("frappe")
    frappe.form_dict = form or {}
    frappe.db = types.SimpleNamespace(get_single_value=lambda dt, f: 0 if enabled else 1)
    auth = types.ModuleType("frappe.auth")
    tf = types.ModuleType("frappe.twofactor")
    calls = []
    tf.confirm_otp_token = lambda lm, otp=None, tmp_id=None: calls.append("orig_confirm") or False
    tf.get_verification_obj = lambda u, t, s: calls.append("orig_verif") or {"method": "Email"}
    tf.get_verification_method = lambda: "Email"
    auth.confirm_otp_token = tf.confirm_otp_token
    frappe.auth, frappe.twofactor = auth, tf
    sys.modules.update({"frappe": frappe, "frappe.auth": auth, "frappe.twofactor": tf})
    return frappe, auth, tf, calls


def _load():
    sys.modules.pop("csd_customizations.sandbox_otp", None)
    import importlib.util, pathlib
    path = pathlib.Path(__file__).resolve().parents[1] / "csd_customizations" / "csd_customizations" / "sandbox_otp.py"
    spec = importlib.util.spec_from_file_location("sandbox_otp_under_test", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_sandbox_code_accepted_when_on():
    frappe, auth, tf, calls = _stub_frappe(enabled=True, form={"otp": "123456"})
    m = _load(); m.install()
    assert auth.confirm_otp_token(object()) is True and calls == []


def test_wrong_code_goes_to_frappe():
    frappe, auth, tf, calls = _stub_frappe(enabled=True, form={"otp": "000000"})
    m = _load(); m.install()
    assert auth.confirm_otp_token(object()) is False and calls == ["orig_confirm"]


def test_off_switch_restores_frappe_behaviour():
    frappe, auth, tf, calls = _stub_frappe(enabled=False, form={"otp": "123456"})
    m = _load(); m.install()
    assert auth.confirm_otp_token(object()) is False and calls == ["orig_confirm"]
    tf.get_verification_obj("u", 1, "s")
    assert calls[-1] == "orig_verif"


def test_verification_prompt_says_sandbox_and_sends_nothing():
    frappe, auth, tf, calls = _stub_frappe(enabled=True)
    m = _load(); m.install()
    v = tf.get_verification_obj("u", 1, "s")
    assert "123456" in v["prompt"] and calls == []
