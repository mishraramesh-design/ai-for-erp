"""Deterministic validation and ordering of change sets. No LLM is involved here (Charter D6)."""
from __future__ import annotations

import ast
import difflib
import re
from dataclasses import asdict, dataclass
from typing import Optional

from .spec import FIELD_TYPES, LAYOUT_TYPES, RECORD_OPS, ChangeSet

FIELDNAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,59}$")
DOCTYPE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9 _-]{1,60}$")
ROLE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9 _-]{1,60}$")
SCRIPT_NAME_RE = re.compile(r"^[A-Za-z0-9 _.\-]{3,120}$")

RESERVED_FIELDNAMES = {
    "name", "owner", "creation", "modified", "modified_by", "docstatus", "idx", "parent", "parenttype",
    "parentfield", "doctype", "amended_from", "naming_series", "workflow_state", "_comments", "_assign",
    "_liked_by", "_user_tags", "items", "meta", "flags",
}
RESERVED_EXCEPT_FOR_DOCTYPES = {"naming_series", "items"}  # allowed in a brand-new DocType's own fields

# Property Setter properties the agent may change, and how the value is stored.
PROPERTY_TYPES = {
    "reqd": "Check", "hidden": "Check", "read_only": "Check", "in_list_view": "Check",
    "in_standard_filter": "Check", "allow_on_submit": "Check", "bold": "Check", "print_hide": "Check",
    "unique": "Check", "in_global_search": "Check", "track_changes": "Check", "allow_auto_repeat": "Check", "allow_import": "Check", "label": "Data", "default": "Text", "options": "Text", "description": "Text",
    "depends_on": "Data", "mandatory_depends_on": "Code", "read_only_depends_on": "Code",
}
# Single DocTypes the configuration agent may edit. Extend deliberately; never wildcard.
SETTING_DOCTYPES = {
    "Selling Settings", "Buying Settings", "Stock Settings", "Accounts Settings", "HR Settings",
    "Manufacturing Settings", "CRM Settings", "Support Settings", "Projects Settings",
    "Log Settings",  # how long logs and sent e-mails (Email Queue) are kept before clean-up
    "CSD Desk Theme",  # desk look and feel: field "css" holds the whole stylesheet, "enabled" switches it on
    "System Settings", "Website Settings",  # only the fields listed in SETTING_FIELDS_ONLY
}
# Settings DocTypes where only named fields may be changed: they carry the sign-in, session and site-wide rules.
SETTING_FIELDS_ONLY = {
    "System Settings": {"session_expiry", "allow_consecutive_login_attempts", "allow_login_after_fail", "enable_password_policy",
                        "minimum_password_score", "language", "time_zone", "enable_two_factor_auth", "two_factor_method", "allowed_file_extensions"},
    "Log Settings": {"logs_to_clear"},
    "Website Settings": {"banner_html", "disable_signup", "home_page"},
}
SETTING_RANGES = {("System Settings", "allow_consecutive_login_attempts"): (1, 50), ("System Settings", "allow_login_after_fail"): (0, 86400),
                  ("System Settings", "minimum_password_score"): (0, 4)}
# Table fields of settings DocTypes that may be replaced as a whole list of rows.
SETTING_TABLE_FIELDS = {("Log Settings", "logs_to_clear")}
SETTING_FIELD_TYPES = {"Data", "Int", "Float", "Currency", "Percent", "Check", "Select", "Link", "Small Text",
                       "Text", "Date", "Duration", "Code"}

REPORT_SQL_FORBIDDEN = re.compile(
    r"\b(insert|update|delete|drop|alter|create|truncate|grant|revoke|replace|call|handler|load_file|outfile|dumpfile|sleep|benchmark|"
    r"information_schema|mysql|performance_schema|lock|unlock|set|use|into)\b|--|/\*|#", re.I)
REPORT_SQL_FORBIDDEN_TABLES = re.compile(r"`?tab(User|Sessions|Session Default|Access Log|OAuth[A-Za-z ]*|Email Account|Email Domain|API Key|Social Login Key)`?|__Auth|__global_search", re.I)


def check_report_sql(query: str) -> list[str]:
    q = (query or "").strip().rstrip(";").strip()
    out = []
    if not re.match(r"^(select|with)\b", q, re.I):
        out.append("The query must start with SELECT (or WITH ... SELECT).")
    if ";" in q:
        out.append("Only one statement is allowed (no semicolons).")
    m = REPORT_SQL_FORBIDDEN.search(q)
    if m:
        out.append(f'The query may only read data; "{m.group(0)}" is not allowed.')
    if REPORT_SQL_FORBIDDEN_TABLES.search(q):
        out.append("The query may not read user, session, key or credential tables.")
    if q.count("(") != q.count(")"):
        out.append("Unbalanced parentheses.")
    return out


SYSTEM_DOCTYPES_NO_NOTIFY = {"Notification", "Notification Log", "Email Queue", "Communication", "Error Log", "Version", "Comment",
                             "Activity Log", "Server Script", "Client Script", "Workflow", "DocType", "Custom Field", "Property Setter", "Scheduled Job Log"}
FORBIDDEN_PY_NAMES = {"exec", "eval", "compile", "open", "__import__", "globals", "locals", "vars", "getattr",
                      "setattr", "delattr", "input", "breakpoint", "exit", "quit"}
WARN_PY_CALLS = ("frappe.db.sql", "frappe.db.commit", "frappe.db.delete", "frappe.delete_doc", "frappe.db.rollback")
FORBIDDEN_JS = (
    (r"\beval\s*\(", "eval()"), (r"\bnew\s+Function\b", "new Function"), (r"\bdocument\.cookie\b", "document.cookie"),
    (r"\bXMLHttpRequest\b", "XMLHttpRequest"), (r"\bfetch\s*\(", "fetch()"), (r"\bimport\s*\(", "dynamic import"),
    (r"\bwindow\.open\b", "window.open"), (r"<\s*script", "script tag"), (r"\blocalStorage\b", "localStorage"),
    (r"\bsessionStorage\b", "sessionStorage"), (r"https?://", "external URL"),
)
STANDARD_DOC_ATTRS = {
    "name", "owner", "creation", "modified", "modified_by", "docstatus", "idx", "parent", "parenttype",
    "parentfield", "doctype", "flags", "meta", "amended_from",
}
STANDARD_DOC_METHODS = {
    "get", "as_dict", "is_new", "db_set", "append", "set", "update", "insert", "save", "submit", "cancel",
    "delete", "reload", "run_method", "get_title", "get_doc_before_save", "has_value_changed", "precision",
    "get_formatted", "is_submittable", "get_password", "add_comment", "notify_update", "get_latest",
}
PHASE = {"create_role": 0, "create_doctype": 1, "add_custom_field": 2, "set_property": 3, "add_client_script": 4,
         "add_server_validation": 4, "create_workflow": 5, "set_setting": 5, "add_permission": 6,
         "create_notification": 7, "create_report": 7, "create_query_report": 7, "create_number_card": 7, "create_dashboard_chart": 7,
         "create_dashboard": 8, "create_html_block": 7, "create_web_page": 7, "create_workspace": 9, "create_web_form": 7, "create_print_format": 7, "seed_records": 8, "create_scheduled_job": 7}


@dataclass
class Issue:
    level: str  # error | warning
    code: str
    message: str
    op_index: int = -1

    def to_dict(self) -> dict:
        return asdict(self)


def has_errors(issues: list) -> bool:
    return any(i.level == "error" for i in issues)


# ---------------------------------------------------------------- ordering
def _doctype_refs(op) -> set:
    refs = set()
    for f in op.fields:
        if f.fieldtype in ("Link", "Table", "Table MultiSelect") and f.options:
            refs.add(f.options)
    return refs


def order_ops(ops: list) -> tuple[list, list]:
    """Stable phase order, then dependency order for create_doctype. Returns (ordered_ops, cyclic_doctype_names)."""
    ordered = sorted(enumerate(ops), key=lambda p: (PHASE.get(p[1].op, 9), p[0]))
    ops = [o for _, o in ordered]
    creates = [o for o in ops if o.op == "create_doctype"]
    names = {o.name for o in creates}
    remaining = list(creates)
    done: list = []
    placed: set = set()
    progressed = True
    while remaining and progressed:
        progressed = False
        for o in list(remaining):
            deps = (_doctype_refs(o) & names) - {o.name}
            if deps <= placed:
                done.append(o)
                placed.add(o.name)
                remaining.remove(o)
                progressed = True
    cyclic = [o.name for o in remaining]
    done.extend(remaining)
    out, it = [], iter(done)
    for o in ops:
        out.append(next(it) if o.op == "create_doctype" else o)
    return out, cyclic


# ---------------------------------------------------------------- validation
class _Ctx:
    def __init__(self, snap):
        self.snap = snap
        self.planned_doctypes: dict = {}  # name -> {"child": bool, "fields": set, "submittable": bool}
        self.planned_fields: dict = {}  # doctype -> set(fieldnames)
        self.planned_roles: set = set()
        self.select_state: dict = {}
        self.planned_records: set = set()  # (doctype, name) of reports/cards/charts created in this change set

    def doctype_exists(self, name: str) -> bool:
        return name in self.planned_doctypes or self.snap.has_doctype(name)

    def is_child(self, name: str) -> bool:
        if name in self.planned_doctypes:
            return self.planned_doctypes[name]["child"]
        m = self.snap.meta(name)
        return bool(m and m.get("istable"))

    def fields(self, name: str) -> set:
        out = set(self.planned_fields.get(name, set()))
        if name in self.planned_doctypes:
            out |= self.planned_doctypes[name]["fields"]
        else:
            out |= self.snap.fieldnames(name)
        return out

    def role_exists(self, role: str) -> bool:
        return role in self.planned_roles or role in self.snap.roles()


def _close(name: str, options) -> str:
    m = difflib.get_close_matches(name, list(options), n=3, cutoff=0.6)
    return f" Did you mean: {', '.join(m)}?" if m else ""


def check_python(script: str, doc_fields: Optional[set], doc_ok: bool) -> list:
    """Static checks for Server Scripts (they run in Frappe's restricted sandbox: no imports, no underscores)."""
    found: list = []
    if not script.strip():
        return [("error", "script_empty", "The script is empty.")]
    if len(script) > 20000:
        return [("error", "script_too_long", "Script is longer than 20,000 characters.")]
    try:
        tree = ast.parse(script)
    except SyntaxError as e:
        return [("error", "python_syntax", f"Python syntax error at line {e.lineno}: {e.msg}")]
    call_funcs = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}

    def top_level_return(node, in_func=False) -> bool:
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, ast.Return) and not in_func:
                return True
            if isinstance(ch, (ast.Lambda,)):
                continue
            if top_level_return(ch, in_func or isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef))):
                return True
        return False

    if top_level_return(tree):
        found.append(("error", "py_top_return", "`return` is not allowed outside a function in a Server Script; use if/else, or put the logic in a def."))
    for n in ast.walk(tree):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            found.append(("error", "py_import", "Imports are not allowed in Server Scripts; use the `frappe` object."))
        elif isinstance(n, ast.Name) and n.id in FORBIDDEN_PY_NAMES:
            found.append(("error", "py_forbidden_name", f"`{n.id}` is not allowed in Server Scripts (restricted Python: no getattr/setattr/import/exec; read fields as doc.fieldname or doc.get('fieldname'))."))
        elif (isinstance(n, ast.Name) and n.id.startswith("_")) or (isinstance(n, (ast.FunctionDef, ast.arg)) and (n.name if isinstance(n, ast.FunctionDef) else n.arg).startswith("_")):
            nm = n.id if isinstance(n, ast.Name) else (n.name if isinstance(n, ast.FunctionDef) else n.arg)
            found.append(("error", "py_underscore_name", f"Name `{nm}` starts with an underscore, which the Server Script sandbox rejects; rename it without the leading underscore."))
        elif isinstance(n, ast.Attribute) and n.attr in ("format", "format_map"):
            found.append(("error", "py_format", "`.format()` is blocked by the Server Script sandbox (\"format is an unsafe attribute\") and makes EVERY save of the document fail; build messages with + and str(), e.g. 'Value ' + str(x) + ' is too low'."))
        elif isinstance(n, ast.Attribute) and n.attr.startswith("_"):
            found.append(("error", "py_underscore_attr", f"Attribute `{n.attr}` starts with an underscore, which the sandbox blocks."))
        elif isinstance(n, ast.While):
            found.append(("warning", "py_while", "A `while` loop can hang a worker; prefer a bounded `for` loop."))
    src = script
    for call in WARN_PY_CALLS:
        if call in src:
            found.append(("warning", "py_risky_call", f"`{call}` is a risky call; make sure it is really needed."))
    if "frappe.throw" not in src and "frappe.msgprint" not in src and "doc." not in src:
        found.append(("warning", "py_no_effect", "The script never touches `doc` or calls frappe.throw/msgprint."))
    if doc_ok and doc_fields is not None:
        seen: set = set()
        for n in ast.walk(tree):
            if (isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "doc"
                    and id(n) not in call_funcs and n.attr not in seen):
                seen.add(n.attr)
                if n.attr not in doc_fields and n.attr not in STANDARD_DOC_ATTRS:
                    found.append(("error", "unknown_doc_field",
                                  f"`doc.{n.attr}` is not a field of this DocType, so the script would fail at runtime."))
        for n in ast.walk(tree):
            if (isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "doc"
                    and id(n) in call_funcs and n.attr not in STANDARD_DOC_METHODS):
                found.append(("warning", "unknown_doc_method", f"`doc.{n.attr}()` is not a known document method."))
    return found


def check_js(script: str, doctype: str, view: str = "Form") -> list:
    found: list = []
    if not script.strip():
        return [("error", "script_empty", "The script is empty.")]
    if len(script) > 20000:
        return [("error", "script_too_long", "Script is longer than 20,000 characters.")]
    for pat, label in FORBIDDEN_JS:
        if re.search(pat, script):
            found.append(("error", "js_forbidden", f"Client script uses {label}, which is not allowed."))
    if "<NL>" in script:
        found.append(("error", "js_line_markers", "The script still contains <NL> line-break markers; they must be real newlines."))
    if view == "List":
        if "frappe.listview_settings" not in script:
            found.append(("error", "js_no_handler", "A List-view script must set frappe.listview_settings['<DocType>'] = {...}."))
    elif "frappe.ui.form.on(" not in script:
        found.append(("error", "js_no_handler", "Client script must register handlers with frappe.ui.form.on(...)."))
    elif doctype not in script:
        found.append(("warning", "js_doctype_mismatch", f'The script does not mention "{doctype}" in its handler.'))
    if script.count("{") != script.count("}") or script.count("(") != script.count(")"):
        found.append(("error", "js_unbalanced", "Brackets or braces are unbalanced."))
    found.append(("warning", "js_unchecked", "JavaScript is checked for safety patterns only, not fully parsed."))
    return found


def _norm_check_value(v) -> Optional[str]:
    if isinstance(v, bool):
        return "1" if v else "0"
    if str(v).strip().lower() in ("1", "true", "yes"):
        return "1"
    if str(v).strip().lower() in ("0", "false", "no"):
        return "0"
    return None


def validate(cs: ChangeSet, snap) -> list:
    issues: list = []
    ctx = _Ctx(snap)
    ordered, cyclic = order_ops(cs.ops)
    if [id(o) for o in ordered] != [id(o) for o in cs.ops]:
        issues.append(Issue("error", "not_ordered", "Operations are not in dependency order; call order_ops first."))
    for name in cyclic:
        issues.append(Issue("error", "doctype_cycle", f'"{name}" is part of a circular Link/Table dependency.'))
    if not cs.ops:
        issues.append(Issue("error", "empty", "The change set has no operations."))
    if len(cs.ops) > 60:
        issues.append(Issue("error", "too_many_ops", "More than 60 operations in one change set; split it by module."))

    def add(level, code, msg, i):
        issues.append(Issue(level, code, msg, i))

    for wf in cs.ops:  # saving a workflow adds the workflow_state field to its DocType itself
        if wf.op == "create_workflow":
            ctx.planned_fields.setdefault(wf.doctype, set()).add("workflow_state")

    rebuilt = {o.name for o in cs.ops if o.op == "create_doctype" and getattr(o, "rebuild", False)}
    broken_seen: set = set()
    for i, op in enumerate(cs.ops):
        dt0 = getattr(op, "doctype", None)
        if dt0 and dt0 not in broken_seen and dt0 not in rebuilt and snap.has_doctype(dt0) and not snap.table_ok(dt0):
            broken_seen.add(dt0)
            add("error", "doctype_broken", f'The database table of "{dt0}" is missing, so nothing can be built on it. '
                f'Rebuild it first with create_doctype (same name, rebuild=true) or leave it out of this plan.', i)
    for i, op in enumerate(cs.ops):
        t = op.op
        if t == "create_role":
            if not ROLE_RE.match(op.role_name):
                add("error", "role_name", f'Invalid role name "{op.role_name}".', i)
            if ctx.role_exists(op.role_name):
                add("warning", "role_exists", f'Role "{op.role_name}" already exists; it will be reused.', i)
            ctx.planned_roles.add(op.role_name)

        elif t == "create_doctype":
            if not DOCTYPE_RE.match(op.name) or op.name != op.name.strip():
                add("error", "doctype_name", f'Invalid DocType name "{op.name}".', i)
            if ctx.doctype_exists(op.name):
                live = snap.erp.get_doc("DocType", op.name) if op.name not in ctx.planned_doctypes else None
                if op.rebuild and live and live.get("custom"):
                    add("warning", "doctype_rebuild", f'Custom DocType "{op.name}" exists and will be rebuilt from this definition (undo restores it).', i)
                elif op.rebuild:
                    add("error", "doctype_rebuild", f'"{op.name}" is not an existing custom DocType, so it cannot be rebuilt.', i)
                else:
                    add("error", "doctype_exists", f'DocType "{op.name}" already exists. To rebuild a broken custom DocType set rebuild=true.', i)
            if op.module not in snap.modules() and op.module != "Custom":
                add("error", "module_missing", f'Module "{op.module}" does not exist. Use "Custom" or an existing module.', i)
            if not op.fields:
                add("error", "no_fields", f'DocType "{op.name}" has no fields.', i)
            seen: set = set()
            for f in op.fields:
                if not FIELDNAME_RE.match(f.fieldname):
                    add("error", "fieldname", f'Invalid fieldname "{f.fieldname}" in {op.name} (lowercase letters, digits, underscores).', i)
                if f.fieldname in RESERVED_FIELDNAMES - RESERVED_EXCEPT_FOR_DOCTYPES:
                    add("error", "fieldname_reserved", f'"{f.fieldname}" is a reserved fieldname (in {op.name}).', i)
                if f.fieldname in seen:
                    add("error", "fieldname_duplicate", f'Duplicate fieldname "{f.fieldname}" in {op.name}.', i)
                seen.add(f.fieldname)
                if f.fieldtype not in FIELD_TYPES:
                    add("error", "fieldtype", f'Unsupported fieldtype "{f.fieldtype}" for {op.name}.{f.fieldname}.', i)
                _check_options(f.fieldtype, f.options, f"{op.name}.{f.fieldname}", ctx, add, i)
                if f.fieldtype == "Table" and f.options and ctx.doctype_exists(f.options) and not ctx.is_child(f.options):
                    add("error", "table_not_child", f'"{f.options}" is not a child table DocType.', i)
            if op.is_child_table and op.is_submittable:
                add("error", "child_submittable", "A child table cannot be submittable.", i)
            if op.naming == "field":
                if not op.name_field or op.name_field not in seen:
                    add("error", "name_field", "naming='field' needs name_field to be one of the fields.", i)
            if op.title_field and op.title_field not in seen:
                add("error", "title_field", f'title_field "{op.title_field}" is not one of the fields.', i)
            if not op.is_child_table and not op.permissions:
                add("error", "no_permissions", f'"{op.name}" has no role permissions; nobody could open it.', i)
            for p in op.permissions:
                if p.role in ("Administrator", "Guest", "All"):
                    add("error", "perm_system_role", f'Role "{p.role}" cannot be granted on a custom DocType; use System Manager, a business role, or a role you create.', i)
                if not ctx.role_exists(p.role):
                    add("error", "role_missing", f'Role "{p.role}" does not exist.' + _close(p.role, snap.roles()), i)
            ctx.planned_doctypes[op.name] = {"child": op.is_child_table, "fields": seen | {"name"},
                                             "submittable": op.is_submittable}

        elif t == "add_custom_field":
            if not ctx.doctype_exists(op.doctype):
                add("error", "doctype_missing", f'DocType "{op.doctype}" does not exist.' + _close(op.doctype, snap.doctypes()), i)
                continue
            if not FIELDNAME_RE.match(op.fieldname):
                add("error", "fieldname", f'Invalid fieldname "{op.fieldname}".', i)
            own = op.doctype in ctx.planned_doctypes or bool((snap.doctypes().get(op.doctype) or {}).get("custom"))
            if not own and not op.fieldname.startswith("custom_"):
                add("error", "custom_prefix", 'Custom fields must start with "custom_" so they never clash with ERPNext upgrades.', i)
            if op.fieldname in RESERVED_FIELDNAMES:
                add("error", "fieldname_reserved", f'"{op.fieldname}" is a reserved fieldname.', i)
            if op.fieldtype not in FIELD_TYPES:
                add("error", "fieldtype", f'Unsupported fieldtype "{op.fieldtype}".', i)
            if op.fieldname in ctx.fields(op.doctype):
                add("error", "field_exists", f'{op.doctype} already has a field "{op.fieldname}".', i)
            if not op.label.strip() and op.fieldtype not in LAYOUT_TYPES:
                add("error", "label", "A label is required.", i)
            _check_options(op.fieldtype, op.options, f"{op.doctype}.{op.fieldname}", ctx, add, i)
            if op.insert_after and op.insert_after not in ctx.fields(op.doctype):
                add("warning", "insert_after_missing", f'"{op.insert_after}" is not a field of {op.doctype}; the field will go at the end.', i)
            if op.reqd and ctx.doctype_exists(op.doctype) and op.doctype not in ctx.planned_doctypes:
                add("warning", "reqd_existing", "Existing records without a value will fail validation when next saved.", i)
            ctx.planned_fields.setdefault(op.doctype, set()).add(op.fieldname)

        elif t == "set_property":
            if not ctx.doctype_exists(op.doctype):
                add("error", "doctype_missing", f'DocType "{op.doctype}" does not exist.' + _close(op.doctype, snap.doctypes()), i)
                continue
            if op.property not in PROPERTY_TYPES:
                add("error", "property", f'Property "{op.property}" is not allowed. Allowed: {", ".join(sorted(PROPERTY_TYPES))}.', i)
                continue
            if op.fieldname and op.fieldname not in ctx.fields(op.doctype):
                add("error", "field_missing", f'{op.doctype} has no field "{op.fieldname}".' + _close(op.fieldname, ctx.fields(op.doctype)), i)
            if op.property == "reqd" and op.fieldname and _norm_check_value(op.value) == "1":
                mf = next((f for f in ((snap.meta(op.doctype) or {}).get("fields") or []) if f.get("fieldname") == op.fieldname), None)
                if mf and (mf.get("read_only") or mf.get("fieldname", "").endswith("_primary_contact") or mf.get("fieldname") in ("primary_address", "naming_series")):
                    add("error", "reqd_autofilled", f'"{op.fieldname}" is filled in by ERPNext itself (read-only), so making it mandatory would stop '
                        f'anyone creating a {op.doctype}. Add your own custom field for this requirement instead.', i)
            if PROPERTY_TYPES[op.property] == "Check" and _norm_check_value(op.value) is None:
                add("error", "property_value", f"{op.property} must be true/false (1/0).", i)
            if op.fieldname and op.property in ("options", "default"):
                mf = next((f for f in ((snap.meta(op.doctype) or {}).get("fields") or []) if f.get("fieldname") == op.fieldname), None)
                if mf and mf.get("fieldtype") == "Select":
                    st = ctx.select_state.setdefault((op.doctype, op.fieldname), {"options": mf.get("options") or "", "default": mf.get("default") or ""})
                    st[op.property] = str(op.value)
                    opts = [o.strip() for o in st["options"].split("\n") if o.strip()]
                    if st["default"] and opts and st["default"] not in opts:
                        add("error", "select_default", f'The default "{st["default"]}" of {op.fieldname} must be one of its options ({", ".join(opts)}); '
                            "otherwise ERPNext rejects every later change to this form.", i)
            if not op.fieldname and op.property not in ("label", "description", "track_changes", "allow_auto_repeat", "allow_import"):
                add("warning", "doctype_level_property", f"{op.property} is normally a field-level property.", i)

        elif t == "add_client_script":
            if not ctx.doctype_exists(op.doctype):
                add("error", "doctype_missing", f'DocType "{op.doctype}" does not exist.' + _close(op.doctype, snap.doctypes()), i)
                continue
            if not SCRIPT_NAME_RE.match(op.name):
                add("error", "script_name", f'Invalid script name "{op.name}".', i)
            for lv, code, msg in check_js(op.script, op.doctype, getattr(op, "view", "Form")):
                add(lv, code, msg, i)
            if snap.doc_exists("Client Script", op.name):
                add("warning", "script_exists", f'Client Script "{op.name}" exists and will be overwritten (undo restores it).', i)

        elif t == "add_server_validation":
            if not ctx.doctype_exists(op.doctype):
                add("error", "doctype_missing", f'DocType "{op.doctype}" does not exist.' + _close(op.doctype, snap.doctypes()), i)
                continue
            if not SCRIPT_NAME_RE.match(op.name):
                add("error", "script_name", f'Invalid script name "{op.name}".', i)
            known = ctx.fields(op.doctype)
            for lv, code, msg in check_python(op.script, known, bool(known)):
                add(lv, code, msg, i)
            if op.event == "permission_query" and "conditions" not in op.script:
                add("error", "permission_query_conditions", "A permission_query script must set `conditions` to an SQL fragment (empty string = no restriction).", i)
            if snap.doc_exists("Server Script", op.name):
                add("warning", "script_exists", f'Server Script "{op.name}" exists and will be overwritten (undo restores it).', i)

        elif t == "set_setting":
            if op.doctype not in SETTING_DOCTYPES:
                add("error", "setting_not_allowed", f'"{op.doctype}" is not on the configuration allow-list: {", ".join(sorted(SETTING_DOCTYPES))}.', i)
                continue
            only = SETTING_FIELDS_ONLY.get(op.doctype)
            if only is not None and op.field not in only:
                add("error", "setting_field_not_allowed", f'On {op.doctype} only these fields may be set: {", ".join(sorted(only))}.', i)
                continue
            rng = SETTING_RANGES.get((op.doctype, op.field))
            if rng:
                try:
                    if not rng[0] <= float(op.value) <= rng[1]:
                        add("error", "setting_range", f"{op.field} must be between {rng[0]} and {rng[1]}.", i)
                        continue
                except (TypeError, ValueError):
                    pass  # the type check below reports it
            m = snap.meta(op.doctype)
            if not m or not m.get("issingle"):
                add("error", "not_single", f'"{op.doctype}" was not found as a settings DocType on this site.', i)
                continue
            f = next((x for x in m["fields"] if x.get("fieldname") == op.field), None)
            if not f:
                add("error", "field_missing", f'{op.doctype} has no field "{op.field}".' + _close(op.field, [x["fieldname"] for x in m["fields"] if x.get("fieldname")]), i)
                continue
            if (op.doctype, op.field) in SETTING_TABLE_FIELDS:
                rows = op.value
                if not isinstance(rows, list) or not rows or not all(
                        isinstance(r, dict) and set(r) <= {"ref_doctype", "days"} and r.get("ref_doctype")
                        and isinstance(r.get("days"), int) and r["days"] > 0 for r in rows):
                    add("error", "setting_value", f"{op.field} needs a list of rows with ref_doctype and days (a whole number above 0).", i)
            elif f.get("fieldtype") not in SETTING_FIELD_TYPES:
                add("error", "setting_type", f'Field type {f.get("fieldtype")} cannot be set this way.', i)
            elif f["fieldtype"] == "Check" and _norm_check_value(op.value) is None:
                add("error", "setting_value", "A checkbox setting must be true/false.", i)
            elif f["fieldtype"] in ("Int", "Float", "Currency", "Percent"):
                try:
                    float(op.value)
                except (TypeError, ValueError):
                    add("error", "setting_value", f"{op.field} needs a number.", i)
            elif f["fieldtype"] == "Select" and f.get("options") and str(op.value) not in f["options"].split("\n"):
                add("error", "setting_value", f'Allowed values for {op.field}: {f["options"].replace(chr(10), ", ")}.', i)

        elif t == "create_workflow":
            _check_workflow(op, ctx, snap, add, i)

        elif t in RECORD_OPS:
            _check_record(op, ctx, snap, add, i)

        elif t == "seed_records":
            _check_seed(op, ctx, snap, add, i)

        elif t == "add_permission":
            if op.doctype in ctx.planned_doctypes:
                add("error", "perm_on_new_doctype", f'Put "{op.doctype}" permissions inside its create_doctype operation.', i)
                continue
            if not snap.has_doctype(op.doctype):
                add("error", "doctype_missing", f'DocType "{op.doctype}" does not exist.' + _close(op.doctype, snap.doctypes()), i)
                continue
            if op.role == "Administrator":
                add("error", "perm_system_role", 'Role "Administrator" cannot be granted permissions; use System Manager or a business role.', i)
            if not ctx.role_exists(op.role):
                add("error", "role_missing", f'Role "{op.role}" does not exist.' + _close(op.role, snap.roles()), i)
            if not 0 <= op.permlevel <= 9:
                add("error", "permlevel", "permlevel must be between 0 and 9.", i)
            if not any(getattr(op, k) for k in ("read", "write", "create", "delete", "submit", "cancel", "amend",
                                                 "report", "export", "print", "email", "share")):
                add("error", "no_rights", "At least one right must be granted.", i)
            add("warning", "perm_high_risk", "Permission changes affect who can see or edit data; review carefully.", i)
    return issues


def _check_workflow(op, ctx, snap, add, i) -> None:
    ctx.planned_fields.setdefault(op.doctype, set()).add("workflow_state")  # Frappe adds this field with the workflow
    if not ctx.doctype_exists(op.doctype):
        add("error", "doctype_missing", f'DocType "{op.doctype}" does not exist.' + _close(op.doctype, snap.doctypes()), i)
        return
    if ctx.is_child(op.doctype):
        add("error", "workflow_child", "A workflow cannot be attached to a child table.", i)
    if not re.match(r"^[A-Za-z0-9 _.\-]{3,120}$", op.name):
        add("error", "workflow_name", f'Invalid workflow name "{op.name}".', i)
    if op.doctype in ctx.planned_doctypes:
        submittable = ctx.planned_doctypes[op.doctype]["submittable"]
    else:
        submittable = bool((snap.meta(op.doctype) or {}).get("is_submittable"))
    existing = snap.active_workflow(op.doctype) if op.doctype not in ctx.planned_doctypes else None
    if existing and existing != op.name:
        add("error", "workflow_active_exists",
            f'{op.doctype} already has the active workflow "{existing}"; activating another would switch it off. '
            f'To change that workflow, repeat its exact name "{existing}" with rebuild=true and the full new definition.', i)
    elif existing == op.name:
        if op.rebuild:
            add("warning", "workflow_rebuild",
                f'Workflow "{op.name}" exists and will be replaced by this definition (undo restores the old one).', i)
        else:
            add("error", "workflow_exists",
                f'Workflow "{op.name}" already exists. To change it set rebuild=true and give its complete states and transitions.', i)
    elif op.rebuild and op.doctype not in ctx.planned_doctypes:
        add("error", "workflow_rebuild", f'There is no active workflow named "{op.name}" on {op.doctype} to rebuild.', i)
    if len(op.states) < 2:
        add("error", "workflow_states", "A workflow needs at least two states.", i)
    names = [s.state for s in op.states]
    if len(set(names)) != len(names):
        add("error", "workflow_state_dup", "State names must be unique.", i)
    status = {s.state: s.doc_status for s in op.states}
    for s in op.states:
        if not ctx.role_exists(s.allow_edit):
            add("error", "role_missing", f'Role "{s.allow_edit}" (state "{s.state}") does not exist.' + _close(s.allow_edit, snap.roles()), i)
        if s.doc_status != 0 and not submittable:
            add("error", "workflow_docstatus", f'State "{s.state}" uses doc status {s.doc_status}, but {op.doctype} is not submittable.', i)
    if op.states and op.states[0].doc_status != 0:
        add("error", "workflow_start", "The first state must be a draft (doc_status 0).", i)
    seen_pairs: set = set()
    for t in op.transitions:
        if t.state not in status or t.next_state not in status:
            add("error", "workflow_transition", f'Transition "{t.action}" refers to an unknown state ({t.state} -> {t.next_state}).', i)
            continue
        if not ctx.role_exists(t.allowed):
            add("error", "role_missing", f'Role "{t.allowed}" (action "{t.action}") does not exist.' + _close(t.allowed, snap.roles()), i)
        a, b = status[t.state], status[t.next_state]
        if (a == 1 and b == 0) or (a == 0 and b == 2) or (a == 2 and b != 2):
            add("error", "workflow_docstatus_flow", f'"{t.action}" moves doc status {a} to {b}, which ERPNext does not allow.', i)
        key = (t.state, t.action)
        if key in seen_pairs:
            add("error", "workflow_dup_action", f'Action "{t.action}" appears twice from state "{t.state}".', i)
        seen_pairs.add(key)
    reach = {op.states[0].state} if op.states else set()
    grew = True
    while grew:
        grew = False
        for t in op.transitions:
            if t.state in reach and t.next_state in status and t.next_state not in reach:
                reach.add(t.next_state)
                grew = True
    for n in names:
        if n not in reach:
            add("warning", "workflow_unreachable", f'State "{n}" can never be reached from "{names[0]}".', i)


def _check_options(fieldtype, options, where, ctx, add, i):
    if fieldtype == "Select" and not (options or "").strip():
        add("error", "select_options", f"{where}: a Select field needs options (one per line).", i)
    if fieldtype in ("Link", "Table", "Table MultiSelect"):
        if not options:
            add("error", "link_options", f"{where}: {fieldtype} needs the target DocType in options.", i)
        elif not ctx.doctype_exists(options):
            add("error", "link_target", f'{where}: target DocType "{options}" does not exist.' + _close(options, ctx.snap.doctypes()), i)


_NUMERIC = ("Int", "Float", "Currency", "Percent", "Duration")
_DOC_REF = re.compile(r"\bdoc\.([A-Za-z_][A-Za-z0-9_]*)")
_STD_DOC_ATTRS = {"name", "owner", "creation", "modified", "modified_by", "docstatus", "idx", "doctype", "parent",
                  "parenttype", "parentfield", "get", "as_dict", "get_formatted", "meta", "flags"}


def _field_type(ctx, doctype: str, field: str) -> str:
    m = ctx.snap.meta(doctype)
    for f in (m or {}).get("fields", []):
        if f.get("fieldname") == field:
            return f.get("fieldtype") or ""
    return ""


def _check_seed(op, ctx, snap, add, i) -> None:
    if not (snap.has_doctype(op.doctype) or op.doctype in ctx.planned_doctypes):
        add("error", "doctype_missing", f'DocType "{op.doctype}" does not exist.' + _close(op.doctype, snap.doctypes()), i)
        return
    if len(op.records) > 50 or not op.records:
        add("error", "seed_size", "seed_records takes 1 to 50 records.", i)
    if op.doctype in ("User", "Role", "DocType", "Custom Field", "Server Script", "Client Script", "Property Setter", "Workflow", "DocPerm"):
        add("error", "seed_doctype", f"Starter records may not be inserted into {op.doctype}.", i)
    if op.doctype in ctx.planned_doctypes:
        return  # fields are validated with the create_doctype operation itself
    meta = snap.meta(op.doctype) or {}
    fields = {f["fieldname"]: f for f in meta.get("fields", [])}
    for n, rec in enumerate(op.records, 1):
        for k, v in rec.items():
            f = fields.get(k)
            if k in ("name", "naming_series"):
                continue
            if k == "docstatus":
                if v not in (0, 1, 2) or (v == 2 and not (getattr(op, "update_existing", False) and getattr(op, "key_field", "") == "name")):
                    add("error", "seed_docstatus", f"Record {n}: docstatus must be 0 (draft) or 1 (submitted); 2 (cancel) only with update_existing and key_field name.", i)
                continue  # ERPNext assigns both; a wrong series string must not fail the whole plan
            if f is None and k in ctx.planned_fields.get(op.doctype, set()):
                continue  # a field added earlier in this same change set
            if f is None:
                add("error", "seed_field", f'Record {n}: "{k}" is not a field of {op.doctype}.', i)
            elif f.get("fieldtype") == "Link" and f.get("options") and isinstance(v, str) and v and f["options"] not in ctx.planned_doctypes \
                    and not snap.doc_exists(f["options"], v):
                add("error", "seed_link", f'Record {n}: {k} "{v}" is not an existing {f["options"]}. Use a real record name from the site or leave it out.', i)
            elif f.get("fieldtype") == "Select" and f.get("options") and str(v) not in f["options"].split("\n"):
                add("error", "seed_select", f'Record {n}: {k} must be one of {f["options"].replace(chr(10), ", ")}.', i)
        for f in ([] if getattr(op, "update_existing", False) else fields.values()):
            if f.get("reqd") and f["fieldname"] != "naming_series" and f["fieldtype"] not in ("Table", "Section Break", "Column Break") and rec.get(f["fieldname"]) in (None, "") and not f.get("default"):
                add("error", "seed_required", f'Record {n}: required field "{f["fieldname"]}" is missing.', i)
                break


def _check_record(op, ctx, snap, add, i) -> None:
    t = op.op
    label = {"create_notification": "Notification", "create_report": "Report", "create_query_report": "Report", "create_number_card": "Number Card",
             "create_dashboard_chart": "Dashboard Chart", "create_dashboard": "Dashboard",
             "create_html_block": "Custom HTML Block", "create_workspace": "Workspace", "create_web_form": "Web Form",
             "create_web_page": "Web Page", "create_print_format": "Print Format", "create_scheduled_job": "Server Script"}[t]
    name = op.label if t == "create_number_card" else op.title if t in ("create_workspace", "create_web_form", "create_web_page") else op.name
    if t == "create_web_page":
        name = op.route
    if t == "create_notification" and op.doctype in SYSTEM_DOCTYPES_NO_NOTIFY:
        add("error", "notify_system", f'A notification on "{op.doctype}" would fire on the platform\'s own records (and can loop). '
            "Set doctype to the business DocType the event happens on, e.g. Purchase Order or Material Request.", i)
        return
    if not re.match(r"^[A-Za-z0-9][A-Za-z0-9 _.\-()/&,]{2,120}$", name or ""):
        add("error", "record_name", f'Invalid {label} name "{name}" (3-120 letters, digits, spaces, - _ . ( ) / & ,).', i)
    if t == "create_web_form":
        from .compiler import web_form_name
        if not re.match(r"^[A-Za-z0-9 ]+$", op.title):
            add("error", "web_title", "A web form title may only use letters, digits and spaces (ERPNext names the page after it).", i)
        name = web_form_name(op.title)
    if snap.doc_exists(label, name):
        add("warning", "record_exists", f'{label} "{name}" exists and will be overwritten (undo restores it).', i)
    ctx.planned_records.add((label, name))
    if t == "create_web_form":
        if not re.match(r"^[a-z0-9][a-z0-9\-]{2,60}$", op.route):
            add("error", "web_route", f'Route "{op.route}" must be a lowercase slug (letters, digits, hyphens), e.g. "supplier-cps".', i)
        if not ctx.doctype_exists(op.doctype):
            add("error", "doctype_missing", f'DocType "{op.doctype}" does not exist.' + _close(op.doctype, snap.doctypes()), i)
            return
        known_w = ctx.fields(op.doctype)
        if not op.fields:
            add("error", "web_fields", "A web form needs at least one field.", i)
        for f in op.fields:
            if f.fieldname not in known_w:
                add("error", "field_missing", f'Web form field "{f.fieldname}" is not a field of {op.doctype}.' + _close(f.fieldname, known_w), i)
            elif op.doctype not in ctx.planned_doctypes:
                ft = _field_type(ctx, op.doctype, f.fieldname)
                from .compiler import web_form_fieldtype
                if ft and web_form_fieldtype(ft) != web_form_fieldtype(f.fieldtype):
                    add("error", "web_fieldtype", f'Field {f.fieldname} is {ft} in {op.doctype}, not {f.fieldtype}.', i)
        for c in op.list_columns:
            if c not in {f.fieldname for f in op.fields}:
                add("error", "web_column", f'List column "{c}" must also be one of the form fields.', i)
        return
    if t == "create_dashboard":
        for c in op.charts:
            if ("Dashboard Chart", c) not in ctx.planned_records and not snap.doc_exists("Dashboard Chart", c):
                add("error", "chart_missing", f'Dashboard chart "{c}" does not exist; create it earlier in the same change set.', i)
        for c in op.cards:
            if ("Number Card", c) not in ctx.planned_records and not snap.doc_exists("Number Card", c):
                add("error", "card_missing", f'Number card "{c}" does not exist; create it earlier in the same change set.', i)
        if not op.charts and not op.cards:
            add("error", "dashboard_empty", "A dashboard needs at least one chart or number card.", i)
        return
    if t == "create_scheduled_job":
        if op.frequency == "Cron" and len((op.cron or "").split()) != 5:
            add("error", "cron_format", 'A Cron job needs a five-field cron expression, e.g. "0 6 * * *".', i)
        for lv, code, msg in check_python(op.script, set(), False):
            add(lv, code, msg, i)
        if not op.script.strip():
            add("error", "script_empty", "The scheduled job has no script.", i)
        if re.search(r"\bdoc\b", op.script):
            add("error", "job_uses_doc", "A scheduled job runs without a document, so `doc` does not exist. Loop over frappe.get_all(...) results instead.", i)
        return
    if t == "create_print_format":
        if not (snap.has_doctype(op.doctype) or op.doctype in ctx.planned_doctypes):
            add("error", "doctype_missing", f'DocType "{op.doctype}" does not exist.' + _close(op.doctype, snap.doctypes()), i)
        low = op.html.lower()
        if "<script" in low or "javascript:" in low or re.search(r"\bon[a-z]+\s*=", low) or "{% import" in low or "__" in low:
            add("error", "print_unsafe", "A print format may not contain scripts, event handlers, imports or dunder access.", i)
        if not op.html.strip():
            add("error", "html_empty", "The print format is empty.", i)
        return
    if t == "create_web_page":
        low = op.html.lower() + op.style.lower()
        if not re.match(r"^[a-z0-9][a-z0-9\-/]{1,80}$", op.route):
            add("error", "page_route", "A page route is lowercase letters, digits, - and / only.", i)
        if "<script" in low or "javascript:" in low or re.search(r"\bon[a-z]+\s*=", low):
            add("error", "html_script", "Pages may not contain scripts or event handlers.", i)
        if "@import" in low or "url(http" in low:
            add("error", "html_external", "Pages may not load external resources.", i)
        for bad in ("__", "get_all", "get_doc", "sql", "import", "eval", "exec", "frappe.db.set", "frappe.db.delete", "enqueue"):
            if bad in low:
                add("error", "page_unsafe", f'A page template may not use "{bad}"; use frappe.get_list(...) or frappe.db.count(...), which run with the viewer\'s own permissions.', i)
                break
        if not op.html.strip():
            add("error", "html_empty", "The page is empty.", i)
        return
    if t == "create_html_block":
        low = op.html.lower() + op.style.lower()
        if "<script" in low or "javascript:" in low or re.search(r"\bon[a-z]+\s*=", low):
            add("error", "html_script", "HTML blocks may not contain scripts or event handlers.", i)
        if "@import" in low or "url(http" in low:
            add("error", "html_external", "HTML blocks may not load external resources.", i)
        if not op.html.strip():
            add("error", "html_empty", "The HTML block is empty.", i)
        if "<style" in op.html.lower():
            add("error", "html_inline_style",
                "Frappe strips an inline <style> tag from an HTML block, so the block would show unstyled. "
                "Put all CSS in the separate `style` field instead.", i)
        return
    if t == "create_workspace":
        for n in op.html_blocks:
            if ("Custom HTML Block", n) not in ctx.planned_records and not snap.doc_exists("Custom HTML Block", n):
                add("error", "block_missing", f'HTML block "{n}" does not exist; create it earlier in the same change set.', i)
        for n in op.cards:
            if ("Number Card", n) not in ctx.planned_records and not snap.doc_exists("Number Card", n):
                add("error", "card_missing", f'Number card "{n}" does not exist; create it earlier in the same change set.', i)
        for n in op.charts:
            if ("Dashboard Chart", n) not in ctx.planned_records and not snap.doc_exists("Dashboard Chart", n):
                add("error", "chart_missing", f'Dashboard chart "{n}" does not exist; create it earlier in the same change set.', i)
        for sc in op.shortcuts:
            if not ctx.doctype_exists(sc.doctype):
                add("error", "doctype_missing", f'Shortcut DocType "{sc.doctype}" does not exist.' + _close(sc.doctype, snap.doctypes()), i)
        for q in op.quick_lists:
            if not ctx.doctype_exists(q.doctype):
                add("error", "doctype_missing", f'Live list DocType "{q.doctype}" does not exist.' + _close(q.doctype, snap.doctypes()), i)
                continue
            qf = ctx.fields(q.doctype) | {"name", "creation", "modified", "owner", "docstatus"}
            for f in q.filters:
                if f.field not in qf:
                    add("error", "field_missing", f'Live list filter "{f.field}" is not a field of {q.doctype}.' + _close(f.field, qf), i)
        for r in op.roles:
            if not ctx.role_exists(r):
                add("error", "role_missing", f'Role "{r}" does not exist.' + _close(r, snap.roles()), i)
        if op.module not in snap.modules():
            add("error", "module_missing", f'Module "{op.module}" does not exist.', i)
        if not (op.cards or op.charts or op.shortcuts or op.html_blocks or op.quick_lists):
            add("error", "workspace_empty", "A workspace needs at least one block.", i)
        return
    dt = op.doctype
    if not ctx.doctype_exists(dt):
        add("error", "doctype_missing", f'DocType "{dt}" does not exist.' + _close(dt, snap.doctypes()), i)
        return
    known = ctx.fields(dt) | {"name", "creation", "modified", "owner", "docstatus"}

    def need(field, what):
        if field and field not in known:
            add("error", "field_missing", f'{what} "{field}" is not a field of {dt}.' + _close(field, known), i)
            return False
        return bool(field)

    for f in ([] if t == "create_query_report" else getattr(op, "filters", [])):
        need(f.field, "Filter field")
    if t == "create_notification":
        if not op.recipients:
            add("error", "no_recipients", "A notification needs at least one recipient (a field or a role).", i)
        for r in op.recipients:
            if not r.field and not r.role:
                add("error", "recipient_empty", "Each recipient needs a field or a role.", i)
            need(r.field, "Recipient field")
            if r.role and not ctx.role_exists(r.role):
                add("error", "role_missing", f'Role "{r.role}" does not exist.' + _close(r.role, snap.roles()), i)
        if op.event == "Value Change" and not need(op.value_changed, "value_changed field"):
            add("error", "value_changed", 'Event "Value Change" needs value_changed (the field to watch).', i)
        if op.event in ("Days Before", "Days After"):
            if not need(op.date_field, "date_field"):
                add("error", "date_field", f'Event "{op.event}" needs date_field.', i)
            if op.days < 0:
                add("error", "days", "days must be zero or more.", i)
        if not op.subject.strip() or not op.message.strip():
            add("error", "notification_text", "A notification needs a subject and a message.", i)
        for src, text in (("condition", op.condition or ""), ("message", op.message), ("subject", op.subject)):
            for ref in sorted(set(_DOC_REF.findall(text))):
                if ref not in known and ref not in _STD_DOC_ATTRS and not ref.startswith("_"):
                    add("error", "field_missing", f'The {src} uses doc.{ref}, which is not a field of {dt}.' + _close(ref, known), i)
        if op.condition:
            try:
                ast.parse(op.condition.strip(), mode="eval")
            except SyntaxError as e:
                add("error", "condition_syntax", f"The condition is not a valid Python expression: {e.msg}.", i)
            if "import" in op.condition or "__" in op.condition:
                add("error", "condition_unsafe", "The condition may not use imports or double underscores.", i)
    elif t == "create_report":
        if not op.columns:
            add("error", "no_columns", "A report needs at least one column.", i)
        for c in op.columns:
            need(c, "Column")
        need(op.sort_by, "sort_by field")
        for r in op.roles:
            if not ctx.role_exists(r):
                add("error", "role_missing", f'Role "{r}" does not exist.' + _close(r, snap.roles()), i)
    elif t == "create_query_report":
        for msg in check_report_sql(op.query):
            add("error", "report_sql", msg, i)
        if not ctx.doctype_exists(op.doctype):
            add("error", "doctype_missing", f'DocType "{op.doctype}" does not exist.' + _close(op.doctype, snap.doctypes()), i)
        for r in op.roles:
            if not ctx.role_exists(r):
                add("error", "role_missing", f'Role "{r}" does not exist.' + _close(r, snap.roles()), i)
        for f in op.filters:
            if f.fieldtype == "Link" and not f.options:
                add("error", "report_filter_link", f'Filter "{f.fieldname}" is a Link and needs the DocType in options.', i)
            if not re.match(r"^[a-z][a-z0-9_]{1,40}$", f.fieldname):
                add("error", "report_filter_name", f'Filter name "{f.fieldname}" must be lower case letters, digits and underscores.', i)
            if f"%({f.fieldname})s" in op.query and not f.reqd and not f.default:
                add("error", "report_filter_optional", f'Filter "{f.fieldname}" is used in the query but is neither mandatory nor given a default; when it is left empty the report fails with a KeyError. '
                    'Make it mandatory with a default such as ALL and compare with (%({0})s = \'ALL\' OR column = %({0})s).'.format(f.fieldname), i)
            if f"%({f.fieldname})s" not in op.query:
                add("warning", "report_filter_unused", f'Filter "{f.fieldname}" is not used in the query as %({f.fieldname})s.', i)
        add("warning", "custom_dev", "A SQL query report is custom development under the RFP; it is read only and is listed in the workbook as script plus configuration.", i)
    elif t == "create_number_card":
        if ctx.doctype_exists(op.doctype) and ctx.is_child(op.doctype):
            add("error", "card_child", f'"{op.doctype}" is a child table; a number card cannot be built on it. Use its parent DocType.', i)
        if op.function != "Count":
            if need(op.field, "Aggregate field"):
                ft = _field_type(ctx, dt, op.field) if dt not in ctx.planned_doctypes else "Float"
                if ft and ft not in _NUMERIC:
                    add("error", "field_numeric", f"{op.function} needs a numeric field; {op.field} is {ft}.", i)
            else:
                add("error", "field_needed", f"{op.function} needs the numeric field to aggregate.", i)
    elif t == "create_dashboard_chart":
        if ctx.doctype_exists(op.doctype) and ctx.is_child(op.doctype):
            add("error", "chart_child", f'"{op.doctype}" is a child table; a dashboard chart cannot be built on it. Chart its parent DocType instead.', i)
        if op.chart_type == "Group By":
            if not need(op.group_by_field, "group_by_field"):
                add("error", "group_by_field", "A Group By chart needs group_by_field.", i)
        else:
            if not need(op.date_field, "date_field"):
                add("error", "date_field", f"A {op.chart_type} chart needs date_field (the time axis).", i)
            if op.chart_type in ("Sum", "Average") and not need(op.value_field, "value_field"):
                add("error", "value_field", f"A {op.chart_type} chart needs value_field.", i)
