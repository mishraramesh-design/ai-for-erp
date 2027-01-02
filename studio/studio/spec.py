"""Typed change-set spec.

The agent may only emit these operations; nothing else is ever applied (Charter D2).
Every operation can be described in plain words, scored for risk, and undone.
"""
from __future__ import annotations

import re
import secrets
import time
from typing import Annotated, Any, Literal, Optional, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

FIELD_TYPES = (
    "Data", "Int", "Float", "Currency", "Percent", "Check", "Date", "Datetime", "Time", "Select", "Link",
    "Dynamic Link", "Text", "Small Text", "Long Text", "Text Editor", "Attach", "Attach Image", "Phone",
    "Rating", "Duration", "Table", "Table MultiSelect", "Read Only", "Section Break", "Column Break",
    "Tab Break", "HTML",
)
LAYOUT_TYPES = ("Section Break", "Column Break", "Tab Break", "HTML")

DOC_EVENTS = {
    "before_insert": "Before Insert",
    "before_validate": "Before Validate",
    "before_save": "Before Save",
    "after_insert": "After Insert",
    "after_save": "After Save",
    "before_submit": "Before Submit",
    "after_submit": "After Submit",
    "before_cancel": "Before Cancel",
    "after_cancel": "After Cancel",
    "before_delete": "Before Delete",
    "after_delete": "After Delete",
}
EventName = Literal[
    "before_insert", "before_validate", "before_save", "after_insert", "after_save", "before_submit",
    "after_submit", "before_cancel", "after_cancel", "before_delete", "after_delete", "permission_query", "api",
]


def api_method_name(name: str) -> str:
    """Path segment of an API-type Server Script: /api/method/<this>. Lower-case letters, digits and underscores only."""
    return re.sub(r"[^a-z0-9_]+", "_", name.strip().lower()).strip("_") or "studio_method"

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


def new_id() -> str:
    """26-character sortable id (time-ordered, ULID-style) used to name ledger files."""
    t = int(time.time() * 1000)
    ts = ""
    for _ in range(10):
        ts = _CROCKFORD[t % 32] + ts
        t //= 32
    return ts + "".join(secrets.choice(_CROCKFORD) for _ in range(16))


def slugify(text: str, prefix: str = "", limit: int = 60) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")
    return (prefix + s)[:limit].strip("_")


class _Op(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AddCustomField(_Op):
    op: Literal["add_custom_field"] = "add_custom_field"
    doctype: str
    fieldname: str
    label: str
    fieldtype: str
    insert_after: Optional[str] = None
    options: Optional[str] = None
    reqd: bool = False
    default: Optional[str] = None
    description: Optional[str] = None
    in_list_view: bool = False
    hidden: bool = False
    read_only: bool = False
    depends_on: Optional[str] = None
    fetch_from: Optional[str] = None  # "<link field>.<source field>", standard auto-populate from a linked record


class SetProperty(_Op):
    op: Literal["set_property"] = "set_property"
    doctype: str
    fieldname: Optional[str] = None  # None = a DocType-level property
    property: str
    value: Any


class AddClientScript(_Op):
    op: Literal["add_client_script"] = "add_client_script"
    doctype: str
    name: str
    script: str
    view: Literal["Form", "List"] = "Form"  # List scripts set frappe.listview_settings['<DocType>'] = {...}


class AddServerValidation(_Op):
    op: Literal["add_server_validation"] = "add_server_validation"
    doctype: str
    event: EventName = "before_save"
    name: str
    script: str


class SetSetting(_Op):
    op: Literal["set_setting"] = "set_setting"
    doctype: str  # a Single DocType such as "Selling Settings"
    field: str
    value: Any


class CreateRole(_Op):
    op: Literal["create_role"] = "create_role"
    role_name: str
    desk_access: bool = True          # False = portal-only role (no /app)
    two_factor_auth: bool = False     # True = users with this role sign in with a second step
    home_page: Optional[str] = None   # page the role lands on after sign-in, e.g. /supplier-home


class AddPermission(_Op):
    op: Literal["add_permission"] = "add_permission"
    doctype: str
    role: str
    permlevel: int = 0
    read: bool = True
    write: bool = False
    create: bool = False
    delete: bool = False
    submit: bool = False
    cancel: bool = False
    amend: bool = False
    report: bool = False
    export: bool = False
    print: bool = False
    email: bool = False
    share: bool = False
    if_owner: Optional[bool] = None  # True = this role sees only documents it created (direct links to others are refused too)
    exact: bool = False  # also switch OFF every right not listed (use to take a right away, e.g. create)


class DocFieldSpec(_Op):
    fieldname: str
    label: str
    fieldtype: str
    options: Optional[str] = None
    reqd: bool = False
    unique: bool = False
    in_list_view: bool = False
    in_standard_filter: bool = False
    default: Optional[str] = None
    description: Optional[str] = None
    depends_on: Optional[str] = None
    read_only: bool = False
    hidden: bool = False
    fetch_from: Optional[str] = None
    mandatory_depends_on: Optional[str] = None  # e.g. eval:doc.workflow_state=='On Hold'


class PermSpec(_Op):
    role: str
    read: bool = True
    write: bool = False
    create: bool = False
    delete: bool = False
    submit: bool = False
    cancel: bool = False
    amend: bool = False
    report: bool = True
    export: bool = False
    print: bool = True
    email: bool = False
    share: bool = False


class CreateDocType(_Op):
    op: Literal["create_doctype"] = "create_doctype"
    name: str
    module: str = "Custom"
    description: Optional[str] = None
    is_child_table: bool = False
    is_submittable: bool = False
    naming: Literal["series", "field", "hash", "prompt"] = "series"
    series_prefix: Optional[str] = None
    name_field: Optional[str] = None
    title_field: Optional[str] = None
    track_changes: bool = True
    rebuild: bool = False  # rebuild an existing custom DocType of this name (also recreates a missing database table)
    fields: list[DocFieldSpec]
    permissions: list[PermSpec] = Field(default_factory=list)


class WorkflowStateSpec(_Op):
    state: str
    doc_status: Literal[0, 1, 2] = 0  # 0 draft, 1 submitted, 2 cancelled
    allow_edit: str  # role that may edit while in this state


class WorkflowTransitionSpec(_Op):
    state: str
    action: str
    next_state: str
    allowed: str  # role that may take this action
    allow_self_approval: bool = True
    condition: Optional[str] = None


class CreateWorkflow(_Op):
    op: Literal["create_workflow"] = "create_workflow"
    rebuild: bool = False  # overwrite the existing workflow of this exact name (states and transitions are replaced; undo restores them)
    name: str
    doctype: str
    states: list[WorkflowStateSpec]
    transitions: list[WorkflowTransitionSpec]


# ------------------------------------------------------------------ recipe ops (notifications, reports, dashboards)
class NotifyRecipient(_Op):
    field: Optional[str] = None  # a field of the document holding an email address / user
    role: Optional[str] = None   # everyone with this role


class CreateNotification(_Op):
    op: Literal["create_notification"] = "create_notification"
    name: str
    doctype: str
    event: Literal["New", "Save", "Submit", "Cancel", "Value Change", "Days Before", "Days After"]
    subject: str
    message: str  # HTML with Jinja, e.g. {{ doc.supplier_name }}
    channel: Literal["Email", "System Notification"] = "Email"
    condition: Optional[str] = None  # Python expression on doc, e.g. doc.status == "Approved"
    value_changed: Optional[str] = None  # field, for event "Value Change"
    date_field: Optional[str] = None     # field, for "Days Before"/"Days After"
    days: int = 0
    recipients: list[NotifyRecipient] = Field(default_factory=list)


class ReportFilter(_Op):
    field: str
    operator: Literal["=", "!=", ">", "<", ">=", "<=", "like", "in", "not in"] = "="
    value: Any = None


class CreateReport(_Op):
    op: Literal["create_report"] = "create_report"
    name: str
    doctype: str
    columns: list[str]
    filters: list[ReportFilter] = Field(default_factory=list)
    sort_by: Optional[str] = None
    sort_desc: bool = True
    roles: list[str] = Field(default_factory=list)  # empty = the DocType's own permissions decide


class QueryReportFilter(_Op):
    fieldname: str   # used in the query as %(fieldname)s
    label: str
    fieldtype: Literal["Data", "Int", "Float", "Currency", "Date", "Link", "Select", "Check"] = "Data"  # ERPNext refuses Percent as a report filter type
    options: str = ""      # Link: the DocType; Select: options separated by newlines
    default: str = ""
    reqd: bool = False


class CreateQueryReport(_Op):
    """A read-only SQL report (a Frappe Query Report): custom development, counted and listed as such."""
    op: Literal["create_query_report"] = "create_query_report"
    name: str
    doctype: str   # reference DocType (permissions and the report's home)
    filters: list[QueryReportFilter] = Field(default_factory=list)
    query: str     # one SELECT (or WITH ... SELECT); columns aliased as "Label:Type/Options:Width", e.g. `tabSales Invoice`.name AS "Invoice:Link/Sales Invoice:140"
    roles: list[str] = Field(default_factory=list)


class CreateNumberCard(_Op):
    op: Literal["create_number_card"] = "create_number_card"
    label: str
    doctype: str
    function: Literal["Count", "Sum", "Average", "Minimum", "Maximum"] = "Count"
    field: Optional[str] = None  # numeric field for Sum/Average/Minimum/Maximum
    filters: list[ReportFilter] = Field(default_factory=list)
    color: Optional[str] = None


class CreateDashboardChart(_Op):
    op: Literal["create_dashboard_chart"] = "create_dashboard_chart"
    name: str
    doctype: str
    chart_type: Literal["Count", "Sum", "Average", "Group By"] = "Group By"
    group_by_field: Optional[str] = None  # Group By: the field whose values become the bars
    date_field: Optional[str] = None      # Count/Sum/Average: the date field of the time axis
    value_field: Optional[str] = None     # Sum/Average: numeric field
    graph: Literal["Line", "Bar", "Pie", "Donut", "Percentage"] = "Bar"
    interval: Literal["Yearly", "Quarterly", "Monthly", "Weekly", "Daily"] = "Monthly"
    timespan: Literal["Last Year", "Last Quarter", "Last Month", "Last Week"] = "Last Year"
    filters: list[ReportFilter] = Field(default_factory=list)


class CreateDashboard(_Op):
    op: Literal["create_dashboard"] = "create_dashboard"
    name: str
    charts: list[str] = Field(default_factory=list)  # names of dashboard charts
    cards: list[str] = Field(default_factory=list)   # labels of number cards


class CreateHtmlBlock(_Op):
    op: Literal["create_html_block"] = "create_html_block"
    name: str
    html: str   # static HTML shown on a workspace; no scripts
    style: str = ""  # CSS scoped to the block


class CreateWebPage(_Op):
    op: Literal["create_web_page"] = "create_web_page"
    title: str
    route: str          # lowercase url slug; an existing page with the same route is overwritten
    html: str           # may use Jinja, e.g. {{ frappe.get_list("Purchase Order", pluck="name")|length }} (runs as the viewer)
    style: str = ""     # CSS for the page


class CreateScheduledJob(_Op):
    op: Literal["create_scheduled_job"] = "create_scheduled_job"
    name: str
    frequency: Literal["Hourly", "Daily", "Weekly", "Monthly", "Cron"] = "Daily"
    cron: str = ""        # only for frequency Cron, e.g. "0 6 * * *"
    script: str           # restricted Python; may create or update documents, e.g. a reminder, an expiry, a revocation


class CreatePrintFormat(_Op):
    op: Literal["create_print_format"] = "create_print_format"
    name: str
    doctype: str
    html: str          # Jinja template, e.g. {{ doc.supplier }}
    css: str = ""


class SeedRecords(_Op):
    op: Literal["seed_records"] = "seed_records"
    doctype: str
    records: list[dict]          # field values; only fields that exist on the DocType
    key_field: str = ""          # when set, a record whose key already exists is skipped
    update_existing: bool = False  # with key_field: update the existing record's listed fields instead (undo restores them)
    set_value: bool = False        # with update_existing and key_field "name": write each listed field directly (frappe.client.set_value). Reaches
                                   # allow-on-submit fields of a submitted document and rows of a child table addressed by their row name
                                   # (e.g. the journal_entry link on an Asset Depreciation Schedule row). A record with docstatus 2 cancels it.


class WorkspaceShortcut(_Op):
    label: str
    doctype: str
    view: Literal["List", "New", "Report Builder", "Dashboard"] = "List"


class WorkspaceQuickList(_Op):
    label: str
    doctype: str
    filters: list[ReportFilter] = Field(default_factory=list)  # e.g. Workflow Action, status = Open: the user's own pending work


class WebFormField(_Op):
    fieldname: str
    fieldtype: str
    label: str = ""
    reqd: bool = False
    read_only: bool = False
    options: str = ""
    default: str = ""
    description: str = ""   # help text shown under the field on the web form (a web form does not read the DocType's own description)


class CreateWebForm(_Op):
    op: Literal["create_web_form"] = "create_web_form"
    title: str
    route: str  # lowercase url slug, also the record name; the page is served at /<route>
    doctype: str
    intro: str = ""
    fields: list[WebFormField]
    list_columns: list[str] = Field(default_factory=list)
    allow_edit: bool = True
    allow_multiple: bool = True
    show_list: bool = True
    button_label: str = "Submit"
    success_message: str = ""
    public: bool = False  # True = anyone may submit without signing in (a registration form); create-only, no list, no edit


class CreateWorkspace(_Op):
    op: Literal["create_workspace"] = "create_workspace"
    title: str
    module: str = "Buying"
    html_blocks: list[str] = Field(default_factory=list)  # names of HTML blocks shown first (banner)
    cards: list[str] = Field(default_factory=list)        # number card labels
    charts: list[str] = Field(default_factory=list)       # dashboard chart names
    shortcuts: list[WorkspaceShortcut] = Field(default_factory=list)
    quick_lists: list[WorkspaceQuickList] = Field(default_factory=list)  # live lists of documents shown on the page
    roles: list[str] = Field(default_factory=list)        # empty = everyone with access to the linked data


RECORD_OPS = {"create_web_page": "Web Page", "create_html_block": "Custom HTML Block", "create_workspace": "Workspace", "create_notification": "Notification", "create_report": "Report", "create_query_report": "Report", "create_number_card": "Number Card",
              "create_dashboard_chart": "Dashboard Chart", "create_dashboard": "Dashboard", "create_web_form": "Web Form",
              "create_print_format": "Print Format", "create_scheduled_job": "Server Script"}


Op = Annotated[
    Union[
        AddCustomField, SetProperty, AddClientScript, AddServerValidation, SetSetting,
        CreateRole, AddPermission, CreateDocType, CreateWorkflow, CreateNotification, CreateReport, CreateQueryReport,
        CreateNumberCard, CreateDashboardChart, CreateDashboard, CreateHtmlBlock, CreateWebPage, CreateWorkspace, CreateWebForm, CreatePrintFormat, SeedRecords, CreateScheduledJob,
    ],
    Field(discriminator="op"),
]
OpAdapter = TypeAdapter(Op)

RISK = {
    "add_custom_field": 0, "create_doctype": 0, "create_role": 0,
    "set_property": 1, "add_client_script": 1, "add_server_validation": 1, "set_setting": 1,
    "add_permission": 2, "create_workflow": 2,
    "create_notification": 1, "create_report": 0, "create_query_report": 1, "create_number_card": 0, "create_dashboard_chart": 0, "create_dashboard": 0,
    "create_html_block": 0, "create_web_page": 0, "create_workspace": 0, "create_web_form": 2,
    "create_print_format": 0, "seed_records": 1, "create_scheduled_job": 1,
}
RISK_LEVELS = ("low", "medium", "high")


def risk_of(ops: list) -> str:
    m = max((RISK[o.op] for o in ops), default=0)
    if any(o.op == "add_server_validation" and o.event == "permission_query" for o in ops):
        m = max(m, 2)  # a permission query decides which rows people can see: a person approves
    if any(o.op == "add_server_validation" and o.event == "api" for o in ops):
        m = max(m, 2)  # an API method can return data to every signed-in user: a person approves
    if any(o.op == "set_setting" and o.doctype in ("System Settings", "Website Settings") for o in ops):
        m = max(m, 2)  # sign-in and site-wide rules can lock people out: a person approves
    if len(ops) > 15:
        m = max(m, 1)
    return RISK_LEVELS[m]


def describe(op) -> str:
    t = op.op
    if t == "add_custom_field":
        s = f'Add {op.fieldtype} field "{op.label}" ({op.fieldname}) to {op.doctype}'
        if op.insert_after:
            s += f" after {op.insert_after}"
        if op.reqd:
            s += ", mandatory"
        if op.options:
            s += ", options: " + op.options.replace("\n", " / ")
        return s
    if t == "set_property":
        target = f'field "{op.fieldname}" of {op.doctype}' if op.fieldname else f"{op.doctype} (form level)"
        return f"Set {op.property} = {op.value} on {target}"
    if t == "add_client_script":
        return f'Add client script "{op.name}" to the {op.doctype} form'
    if t == "add_server_validation" and op.event == "api":
        return f'Add API method "{api_method_name(op.name)}" (called from the {op.doctype} form)'
    if t == "add_server_validation":
        return f'Add server script "{op.name}" on {op.doctype} ({op.event.replace("_", " ")})'
    if t == "set_setting":
        return f"Set {op.doctype} › {op.field} = {op.value}"
    if t == "create_role":
        return f'Create role "{op.role_name}"'
    if t == "add_permission":
        rights = [k for k in ("read", "write", "create", "delete", "submit", "cancel", "amend", "report",
                              "export", "print", "email", "share") if getattr(op, k)]
        return f'Grant role "{op.role}" on {op.doctype} (level {op.permlevel}): {", ".join(rights) or "nothing"}'
    if t == "create_workflow":
        return (f'Create workflow "{op.name}" on {op.doctype}: {len(op.states)} states, '
                f'{len(op.transitions)} transitions')
    if t == "create_notification":
        return f'Create {op.channel.lower()} notification "{op.name}" on {op.doctype} ({op.event})'
    if t == "create_report":
        return f'Create report "{op.name}" on {op.doctype} with {len(op.columns)} columns'
    if t == "create_query_report":
        return f'Create SQL query report "{op.name}" on {op.doctype} (custom development, read only)'
    if t == "create_number_card":
        return f'Create number card "{op.label}": {op.function}{" of " + op.field if op.field else ""} on {op.doctype}'
    if t == "create_dashboard_chart":
        return f'Create {op.graph.lower()} chart "{op.name}" on {op.doctype}'
    if t == "create_dashboard":
        return f'Create dashboard "{op.name}" with {len(op.charts)} chart(s) and {len(op.cards)} number card(s)'
    if t == "create_web_form":
        return f'Create portal web form "{op.title}" (/{op.route}) on {op.doctype} with {len(op.fields)} field(s)'
    if t == "create_scheduled_job":
        return f'Create {op.frequency.lower()} scheduled job "{op.name}"'
    if t == "create_print_format":
        return f'Create print format "{op.name}" for {op.doctype}'
    if t == "seed_records":
        return f'Insert {len(op.records)} starter record(s) into {op.doctype}'
    if t == "create_web_page":
        return f'Create website page "{op.title}" at /{op.route}'
    if t == "create_html_block":
        return f'Create workspace HTML block "{op.name}"'
    if t == "create_workspace":
        return (f'Create workspace "{op.title}" with {len(op.cards)} number card(s), {len(op.charts)} chart(s) and '
                f'{len(op.shortcuts)} shortcut(s)' + (f' and {len(op.quick_lists)} live list(s)' if op.quick_lists else ''))
    if t == "create_doctype":
        kind = "child table" if op.is_child_table else "DocType"
        s = f'Create {kind} "{op.name}" in module {op.module} with {len(op.fields)} fields'
        if op.permissions:
            s += f" and {len(op.permissions)} role permission(s)"
        return s
    return t


class ChangeSet(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str = Field(default_factory=new_id)
    title: str = ""
    intent: str = ""
    summary: str = ""
    source: Literal["rule", "pattern", "replicate", "llm", "plan", "explicit"] = "llm"
    ops: list[Op]
    status: Literal["proposed", "applying", "applied", "failed", "undoing", "undone", "discarded"] = "proposed"
    created_at: float = Field(default_factory=time.time)
    created_by: str = ""
    session_id: str = ""
    pattern_id: Optional[str] = None
    promoted_pattern: Optional[str] = None
    requirement_ids: list[int] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)
    not_covered: list[dict] = Field(default_factory=list)
    llm_calls: int = 0
    warnings: list[str] = Field(default_factory=list)
    issues: list[dict] = Field(default_factory=list)
    steps: list[dict] = Field(default_factory=list)
    progress: dict = Field(default_factory=lambda: {"done": 0, "total": 0})
    error: str = ""

    def risk(self) -> str:
        return risk_of(self.ops)

    def to_public(self) -> dict:
        d = self.model_dump(mode="json", exclude={"steps"})
        d["risk"] = self.risk()
        d["lines"] = [describe(o) for o in self.ops]
        d["steps"] = [
            {k: v for k, v in s.items() if k in ("i", "op", "status", "note", "error")} for s in self.steps
        ]
        return d


def _strip_frappe_imports(src: str) -> str:
    """Server Scripts run in a sandbox where `frappe` is already available. Models often start with `import frappe` or
    `from frappe.utils import x`; rewrite those deterministically instead of failing the whole plan."""
    import re as _re
    out = []
    for line in src.splitlines():
        t = line.strip()
        ind = line[: len(line) - len(line.lstrip())]
        if _re.fullmatch(r"import\s+frappe", t):
            continue
        m = _re.fullmatch(r"from\s+frappe\.utils\s+import\s+(.+)", t)
        if m:
            for part in m.group(1).split(","):
                name = part.strip().split(" as ")[-1].strip()
                real = part.strip().split(" as ")[0].strip()
                if name and real.isidentifier():
                    out.append(f"{ind}{name} = frappe.utils.{real}")
            continue
        out.append(line)
    return "\n".join(out)


def normalize_ops(ops) -> list:
    """Tolerate the common ways a model mis-shapes an operation, so one slip does not discard a whole plan."""
    if not isinstance(ops, list):
        return []
    out = []
    for o in ops:
        if not isinstance(o, dict):
            out.append(o)
            continue
        o = {k: v for k, v in o.items() if v is not None}
        if "op" not in o:
            for alt in ("type", "operation", "action", "kind"):
                if isinstance(o.get(alt), str):
                    o["op"] = o.pop(alt)
                    break
            else:
                if len(o) == 1:
                    (k, v), = o.items()
                    if str(k).lower().replace("-", "_").replace(" ", "_") in RISK and isinstance(v, dict):
                        o = {**v, "op": k}
        if isinstance(o.get("op"), str):
            o["op"] = o["op"].strip().lower().replace("-", "_").replace(" ", "_")
        if o.get("op") in ("add_client_script", "add_server_validation", "create_workflow") and isinstance(o.get("name"), str):
            import re as _re
            o["name"] = _re.sub(r"\s+", " ", _re.sub(r"[^A-Za-z0-9 _.\-()&,]", "", o["name"].replace("/", "-"))).strip()
        if o.get("op") in ("create_number_card", "create_report", "create_dashboard_chart") and "filters" in o:
            f = o["filters"]
            if isinstance(f, dict):
                f = [{"field": k, "value": v} for k, v in f.items()]
            elif isinstance(f, str):
                f = []
            if isinstance(f, list):
                fixed = []
                for x in f:
                    if isinstance(x, (list, tuple)) and len(x) >= 3:   # [doctype, field, op, value] or [field, op, value]
                        x = {"field": x[-3], "operator": x[-2], "value": x[-1]}
                    if isinstance(x, dict):
                        fixed.append(x)
                f = fixed
            o["filters"] = f
        if o.get("op") == "create_dashboard_chart" and "timespan" in o:
            ts = str(o["timespan"]).lower()
            o["timespan"] = ("Last Week" if "week" in ts or "7" in ts else "Last Month" if "month" in ts and not any(c in ts for c in ("3", "6", "12")) or "30" in ts
                             else "Last Quarter" if "quarter" in ts or "3 month" in ts or "90" in ts else "Last Year")
        if o.get("op") == "add_server_validation" and isinstance(o.get("script"), str):
            o["script"] = _strip_frappe_imports(o["script"])
        for k in ("value_changed", "date_field", "sort_by", "field"):
            if isinstance(o.get(k), dict):
                v = o[k].get("field") or o[k].get("fieldname") or next(iter(o[k].values()), None)
                o[k] = str(v) if v else None
            elif isinstance(o.get(k), list):
                o[k] = str(o[k][0]) if o[k] else None
            elif o.get(k) is not None and not isinstance(o[k], str) and o.get("op") in RECORD_OPS:
                o[k] = str(o[k])
        o = _drop_unknown_keys(o)
        if isinstance(o.get("days"), str) and o["days"].strip().lstrip("-").isdigit():
            o["days"] = int(o["days"])
        out.append(o)
    return _fold_new_doctype_properties(out)


def _drop_unknown_keys(o: dict) -> dict:
    """A model sometimes adds a harmless key that the operation does not have (send_system_notification, notes).
    Dropping it is safer than discarding the whole plan; every real field is still checked by the validators."""
    cls = _OP_CLASSES().get(o.get("op"))
    if not cls:
        return o
    allowed = set(cls.model_fields)
    return {k: v for k, v in o.items() if k in allowed}


def _OP_CLASSES() -> dict:
    out = {}
    for c in _Op.__subclasses__():
        f = c.model_fields.get("op")
        if f is not None and f.default is not None:
            out[f.default] = c
    return out


_FOLD_BOOL = {"reqd", "unique", "in_list_view", "in_standard_filter", "read_only", "hidden"}
_FOLD_TEXT = {"options", "default", "description", "depends_on", "fetch_from", "label"}


def _fold_new_doctype_properties(ops: list) -> list:
    """A model often creates a DocType and then tunes its fields with set_property (options, mandatory, list view).
    Those properties belong in the create_doctype field definition, where the validators and the compiler see them,
    so move them there and drop the separate step."""
    new = {o.get("name"): o for o in ops if isinstance(o, dict) and o.get("op") == "create_doctype" and isinstance(o.get("fields"), list)}
    if not new:
        return ops
    out = []
    for o in ops:
        if isinstance(o, dict) and o.get("op") == "set_property" and o.get("doctype") in new and o.get("fieldname"):
            prop, val = o.get("property"), o.get("value")
            f = next((f for f in new[o["doctype"]]["fields"] if isinstance(f, dict) and f.get("fieldname") == o["fieldname"]), None)
            if f is not None and prop in _FOLD_BOOL:
                f[prop] = str(val).strip().lower() in ("1", "true", "yes")
                continue
            if f is not None and prop in _FOLD_TEXT and val is not None:
                f[prop] = str(val)
                continue
        out.append(o)
    return out


class LlmProposal(BaseModel):
    """What the language model returns: either an answer, or an answer plus operations."""
    model_config = ConfigDict(extra="ignore")
    reply: str = ""
    title: str = ""
    summary: str = ""
    ops: list[Op] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    covered: list[int] = Field(default_factory=list)
    not_covered: list[dict] = Field(default_factory=list)
