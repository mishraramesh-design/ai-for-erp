"""Sandbox one-time code for the second sign-in step (PoC stand-in).

Until an SMS gateway or outgoing e-mail account is connected, users whose roles have two-factor
sign-in switched on can enter one fixed demonstration code (123456) as the second step. Nothing is
sent. Their password is still checked first.

Switch it off: System Settings > "Turn off the sandbox one-time code". With it off, Frappe's own
e-mail / SMS / authenticator-app codes apply again. Switch it off before any real use.
"""
import frappe

SANDBOX_CODE = "123456"
_installed = False


def sandbox_enabled() -> bool:
    try:
        return not frappe.db.get_single_value("System Settings", "custom_sandbox_otp_off")
    except Exception:
        return False


def install(*args, **kwargs):
    """before_request hook: wrap Frappe's two-factor functions once per process."""
    global _installed
    if _installed:
        return
    import frappe.auth as fauth
    import frappe.twofactor as tf

    original_confirm = tf.confirm_otp_token
    original_verification = tf.get_verification_obj

    def confirm_otp_token(login_manager, otp=None, tmp_id=None):
        code = otp or frappe.form_dict.get("otp")
        if code and str(code).strip() == SANDBOX_CODE and sandbox_enabled():
            return True
        return original_confirm(login_manager, otp, tmp_id)

    def get_verification_obj(user, token, otp_secret):
        if sandbox_enabled():
            return {
                "token_delivery": True,
                "prompt": "Demonstration mode: enter the sandbox code 123456. No SMS or e-mail is sent.",
                "method": tf.get_verification_method() or "Email",
                "setup": True,
            }
        return original_verification(user, token, otp_secret)

    tf.confirm_otp_token = confirm_otp_token
    fauth.confirm_otp_token = confirm_otp_token
    tf.get_verification_obj = get_verification_obj
    _installed = True
