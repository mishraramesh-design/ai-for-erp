import os
import re
import pytest
import yaml
from fastapi.testclient import TestClient

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
os.environ["HELPKIT_MISS_LOG"] = os.path.join(HERE, "_misses.jsonl")

from helpkit.ontology import Ontology
from helpkit.engine import Engine, lev, squash
from helpkit import app as appmod

onto = Ontology().load_dir(os.path.join(ROOT, "kb"))
eng = Engine(onto)
PH = yaml.safe_load(open(os.path.join(HERE, "phrases.yaml")))


def test_kb_has_no_errors():
    assert onto.errors == []


def test_every_action_links_real_states():
    states = {(n["doctype"], n["state"]) for n in onto.of("state")}
    for a in onto.of("action"):
        assert (a["doctype"], a["from"]) in states and (a["doctype"], a["to"]) in states


def test_lev_and_squash():
    assert lev("asign", "assign") == 1
    assert squash("aproval") == squash("approval")


@pytest.mark.parametrize("p", PH, ids=[p["q"] for p in PH])
def test_messy_phrase_reaches_entry(p):
    r = eng.ask(p["q"], {"doctype": "Case"})
    ids = [r.get("id")] + [o["id"] for o in r.get("options", [])]
    assert p["expect"] in ids, (r["band"], ids)


def test_overall_accuracy_first_answer():
    hit = sum(1 for p in PH if eng.ask(p["q"], {"doctype": "Case"}).get("id") == p["expect"])
    assert hit / len(PH) >= 0.75


def test_unknown_gets_topic_list_not_a_guess():
    r = eng.ask("zzqq blorp", {"doctype": "Case"})
    assert r["band"] == "none" and r["options"]


def test_refused_message_is_explained():
    r = eng.ask("why", {"doctype": "Case", "message": "custom_case_type is required when custom_waiver_amount is provided"})
    assert r["id"] == "E-WAIVERTYPE" and r["via"] == "message"


def test_role_narrows_next_step():
    assert onto.next_actions("Case", "Resolved", ["Department Head"]) == []
    assert [a["label"] for a in onto.next_actions("Case", "Resolved", ["HR Reviewer"])] == ["Close the case"]
    assert [a["label"] for a in onto.next_actions("Case", "Escalated", ["Department Head"])] == ["Resolve the escalated case (Department Head)"]


def test_api_and_sense():
    c = TestClient(appmod.app)
    assert c.get("/health").json()["kb_errors"] == 0
    r = c.post("/ask", json={"text": "sumbit kaise kare", "context": {"doctype": "Case", "roles": ["HR Reviewer"]}}).json()
    assert r["band"] == "answer"
    s = c.post("/sense", json={"context": {"doctype": "Case", "state": "Draft", "roles": ["HR Reviewer"]}}).json()
    assert s["hint"]["next"][0]["label"] == "Submit the case"
    assert c.get("/widget.js").status_code == 200


def test_slm_off_by_default(monkeypatch):
    from helpkit import slm
    monkeypatch.delenv("HELPKIT_SLM_URL", raising=False)
    assert not slm.enabled() and slm.rewrite("abc") == "abc"


def test_slm_failure_falls_back(monkeypatch):
    from helpkit import slm
    monkeypatch.setenv("HELPKIT_SLM_URL", "http://127.0.0.1:9")
    assert slm.rewrite("how submit", timeout=1) == "how submit"
    c = TestClient(appmod.app)
    assert c.post("/ask", json={"text": "how to submit case", "context": {"doctype": "Case"}}).json()["band"] == "answer"


def test_no_external_urls_in_shipped_files():
    allowed = re.compile(r"^https?://(127\.0\.0\.1|localhost|example\.)")
    bad = []
    for base in ("helpkit", "static", "kb", "proxy"):
        for dp, _, fs in os.walk(os.path.join(ROOT, base)):
            for f in fs:
                if f.endswith((".py", ".js", ".css", ".yaml", ".template", ".conf", ".html")):
                    for u in re.findall(r"https?://[^\s\"')>]+", open(os.path.join(dp, f), encoding="utf-8").read()):
                        if not allowed.match(u) and "{" not in u:
                            bad.append((f, u))
    assert bad == []


@pytest.mark.parametrize("q", ["what am i supposed to do on this form", "now what", "is form mein mujhe kya karna hai", "what next"])
def test_what_do_i_do_here(q):
    r = eng.ask(q, {"doctype": "Case", "is_new": True, "roles": ["HR Reviewer"]})
    assert r["id"] == "GUIDE"
    assert "Title" in r["steps"][0] and "Reporter" in r["steps"][0]
    assert any("Submit the case" in t for t in r["steps"])


def test_guide_other_role_and_later_state():
    r = eng.ask("what should i do", {"doctype": "Case", "state": "Escalated", "roles": ["HR Reviewer"]})
    assert "Department Head" in r["steps"][-1]
    r = eng.ask("what should i do", {"doctype": "Case", "state": "Closed", "roles": ["HR Reviewer"]})
    assert "Nothing more" in r["steps"][-1]


def test_checklist_per_state_and_role():
    c = TestClient(appmod.app)
    s = c.post("/sense", json={"context": {"doctype": "Case", "state": "Draft", "roles": ["HR Reviewer"]}}).json()
    labels = [i["label"] for i in s["checklist"]]
    assert labels[0] == "Fill Title" and any("Submit" in l for l in labels)
    s = c.post("/sense", json={"context": {"doctype": "Case", "state": "Escalated", "roles": ["HR Reviewer"]}}).json()
    assert s["checklist"][0]["waiting_for"] == "Department Head"


def test_refusal_names_the_field_to_mark():
    c = TestClient(appmod.app)
    s = c.post("/sense", json={"context": {"doctype": "Case", "state": "Draft", "roles": ["HR Reviewer"],
              "message": "custom_related_urc (Customer) is required for Waiver of Penal Interest cases"}}).json()
    assert s["error"]["fields"] == ["custom_related_urc"]
