"""Knowledge base as a small ontology: typed nodes in YAML files, checked and compiled in memory.

Node types: screen, field, state, action, rule, error, task, term, faq.
Everything the helper says comes from these nodes. Nothing is generated at run time.
"""
import os
import re
import yaml
from dataclasses import dataclass, field

TYPES = {"screen", "field", "state", "action", "rule", "error", "task", "term", "faq", "checklist"}
STATUSES = ("draft", "reviewed", "approved")
MIN_PHRASES = 3  # an authored entry must come with at least this many example phrases


@dataclass
class Entry:
    id: str
    kind: str
    title: str
    doctype: str = "*"
    states: list = field(default_factory=list)
    roles: list = field(default_factory=list)
    fields: list = field(default_factory=list)
    summary: str = ""
    steps: list = field(default_factory=list)
    rule: str = ""
    example: str = ""
    who: str = ""
    source: str = ""
    status: str = "draft"
    version: int = 1
    phrases: list = field(default_factory=list)
    pattern: str = ""
    variants: list = field(default_factory=list)
    next_from_graph: bool = False


class Ontology:
    def __init__(self):
        self.nodes = []
        self.entries = {}
        self.terms = {"stop": [], "map": {}, "abbrev": {}}
        self.errors = []

    # ---------- loading
    def load_dir(self, root):
        for dp, _, files in os.walk(root):
            for f in sorted(files):
                if f.endswith((".yaml", ".yml")):
                    with open(os.path.join(dp, f), encoding="utf-8") as fh:
                        data = yaml.safe_load(fh) or []
                    if isinstance(data, dict):
                        self._terms_file(data, f)
                    else:
                        for n in data:
                            n["_file"] = f
                            self.nodes.append(n)
        self._build()
        return self

    def _terms_file(self, d, fname):
        t = self.terms
        t["stop"] += [str(x).lower() for x in d.get("stopwords", [])]
        t["map"].update({str(k).lower(): str(v).lower() for k, v in (d.get("map") or {}).items()})
        t["abbrev"].update({str(k).lower(): str(v).lower() for k, v in (d.get("abbrev") or {}).items()})

    # ---------- graph helpers
    def of(self, kind, doctype=None):
        return [n for n in self.nodes if n.get("type") == kind and (doctype is None or n.get("doctype") == doctype)]

    def checklist(self, doctype, state, roles=()):
        for n in self.of("checklist", doctype):
            if n["state"] == state:
                items = []
                for it in n.get("items", []):
                    it = dict(it)
                    if it.get("roles") and roles and not set(it["roles"]) & set(roles):
                        it["waiting_for"] = ", ".join(it["roles"])
                    items.append(it)
                return items
        return []

    def next_actions(self, doctype, state, roles=()):
        acts = [a for a in self.of("action", doctype) if a.get("from") == state]
        if roles:
            acts = [a for a in acts if not a.get("roles") or set(a["roles"]) & set(roles)]
        return acts

    # ---------- compile nodes into searchable entries
    def _build(self):
        states = {(n["doctype"], n["state"]) for n in self.of("state")}
        rules = {n["id"]: n for n in self.of("rule")}
        for n in self.nodes:
            t = n.get("type")
            if t not in TYPES:
                self.errors.append(f"{n.get('_file')}: unknown type {t!r}")
                continue
            e = None
            st = n.get("status", "draft")
            if st not in STATUSES:
                self.errors.append(f"{n.get('id', n.get('doctype'))}: bad status {st!r}")
            common = dict(status=st, version=int(n.get("version", 1)), source=n.get("source", ""), doctype=n.get("doctype", "*"))
            if t == "field":
                e = Entry(id=f"F:{n['doctype']}.{n['fieldname']}", kind=t, title=n.get("label", n["fieldname"]),
                          fields=[n["fieldname"]], summary=n.get("help", ""), rule=self._rule_text(n, rules),
                          example=n.get("example", ""), phrases=[n.get("label", n["fieldname"])] + n.get("phrases", []), **common)
            elif t == "state":
                e = Entry(id=f"S:{n['doctype']}.{n['state']}", kind=t, title=f"{n['state']}: what it means",
                          states=[n["state"]], summary=n.get("meaning", ""), next_from_graph=True,
                          phrases=[n["state"], f"what is {n['state']}", f"status {n['state']}"] + n.get("phrases", []), **common)
            elif t == "action":
                if (n["doctype"], n["from"]) not in states:
                    self.errors.append(f"action {n.get('label')}: unknown from-state {n['from']}")
                if (n["doctype"], n["to"]) not in states:
                    self.errors.append(f"action {n.get('label')}: unknown to-state {n['to']}")
                e = Entry(id=f"A:{n['doctype']}.{n['from']}>{n['to']}", kind=t, title=f"How to {n['label']}",
                          states=[n["from"]], roles=n.get("roles", []), summary=n.get("help", f"{n['label']} moves the record from {n['from']} to {n['to']}."),
                          who=", ".join(n.get("roles", [])), rule=self._rule_text(n, rules), steps=n.get("steps", []),
                          phrases=[n["label"], f"how to {n['label']}"] + n.get("phrases", []), **common)
            elif t == "rule":
                for f_ in n.get("fields", []):
                    pass
                e = Entry(id=n["id"], kind=t, title=n["title"], fields=n.get("fields", []), summary=n.get("text", ""),
                          example=n.get("example", ""), phrases=n.get("phrases", []), **common)
            elif t == "error":
                r = rules.get(n.get("rule"))
                e = Entry(id=n["id"], kind=t, title=n.get("title") or (n["phrases"][0].capitalize() if n.get("phrases") else n["id"]), pattern=n["pattern"],
                          summary=n.get("cause", ""), steps=[n["fix"]] if n.get("fix") else [],
                          rule=(r or {}).get("text", ""), example=(r or {}).get("example", ""),
                          fields=n.get("fields", []), phrases=n.get("phrases", []), **common)
                try:
                    re.compile(n["pattern"], re.I)
                except re.error as ex:
                    self.errors.append(f"{n['id']}: bad pattern {ex}")
            elif t == "task":
                e = Entry(id=n["id"], kind=t, title=n["title"], summary=n.get("summary", ""), steps=n.get("steps", []),
                          who=", ".join(n.get("roles", [])), phrases=n.get("phrases", []), **common)
            elif t in ("faq", "term"):
                e = Entry(id=n["id"], kind=t, title=n["title"], summary=n.get("answer", ""), example=n.get("example", ""),
                          phrases=n.get("phrases", []) + n.get("aliases", []), **common)
            if t == "checklist":
                for it in n.get("items", []):
                    if it.get("done") not in ("filled", "saved", "moves", "optional"):
                        self.errors.append(f"checklist {n.get('state')}: bad done {it.get('done')!r}")
                    if it.get("field") and not any(f.get("fieldname") == it["field"] and f.get("doctype") == n["doctype"] for f in self.of("field")):
                        self.errors.append(f"checklist {n.get('state')}: unknown field {it['field']}")
                continue
            if e is None:
                continue
            e.variants = n.get("variants", [])
            if e.id in self.entries:
                self.errors.append(f"duplicate id {e.id}")
            self.entries[e.id] = e
        self._validate(rules)

    @staticmethod
    def _rule_text(n, rules):
        out = []
        for rid in n.get("rules", []):
            r = rules.get(rid)
            if r:
                out.append(r.get("text", ""))
        return " ".join(out)

    def _validate(self, rules):
        for n in self.nodes:
            for rid in n.get("rules", []) or []:
                if rid not in rules:
                    self.errors.append(f"{n.get('id', n.get('label'))}: unknown rule {rid}")
            if n.get("type") == "error" and n.get("rule") and n["rule"] not in rules:
                self.errors.append(f"{n['id']}: unknown rule {n['rule']}")
        for e in self.entries.values():
            authored = e.kind in ("rule", "error", "task", "faq", "term")
            if authored and e.status != "draft" and len(e.phrases) < MIN_PHRASES:
                self.errors.append(f"{e.id}: needs at least {MIN_PHRASES} example phrases to leave draft")
            if authored and not e.summary:
                self.errors.append(f"{e.id}: empty text")

    # ---------- how complete is it
    def coverage(self):
        """Per screen: share of fields, states and actions that have real text (not just a label)."""
        out = {}
        for s in self.of("screen"):
            d = s["doctype"]
            parts = {}
            for kind, key in (("field", "help"), ("state", "meaning"), ("action", "help")):
                nodes = self.of(kind, d)
                done = [n for n in nodes if n.get(key)]
                parts[kind] = (len(done), len(nodes))
            out[d] = parts
        return out
