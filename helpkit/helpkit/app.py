import json
import os
import time
from collections import deque

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from . import slm
from .engine import Engine
from .ontology import Ontology

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
KB_DIR = os.environ.get("HELPKIT_KB", os.path.join(ROOT, "kb"))
STATIC = os.path.join(ROOT, "static")
MISS_LOG = os.environ.get("HELPKIT_MISS_LOG", "/data/misses.jsonl")

app = FastAPI(title="helpkit", docs_url=None, redoc_url=None)
onto = Ontology().load_dir(KB_DIR)
eng = Engine(onto)
recent = deque(maxlen=200)


def _log_miss(text, ctx, res):
    rec = {"t": int(time.time()), "q": text[:300], "cleaned": res.get("cleaned"), "doctype": ctx.get("doctype"),
           "state": ctx.get("state"), "band": res.get("band")}
    recent.append(rec)
    try:
        os.makedirs(os.path.dirname(MISS_LOG), exist_ok=True)
        with open(MISS_LOG, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec) + "\n")
    except OSError:
        pass


def _ctx(d):
    d = d or {}
    return {"doctype": d.get("doctype"), "state": d.get("state"), "field": d.get("field"),
            "roles": [str(r) for r in (d.get("roles") or [])][:40], "message": (d.get("message") or "")[:400], "is_new": bool(d.get("is_new"))}


@app.get("/health")
def health():
    return {"ok": True, "entries": len(onto.entries), "kb_errors": len(onto.errors), "slm": slm.enabled()}


@app.post("/ask")
async def ask(req: Request):
    body = await req.json()
    text = str(body.get("text", ""))[:500]
    ctx = _ctx(body.get("context"))
    used = text
    if slm.enabled() and text.strip():
        used = slm.rewrite(text)
    res = eng.ask(used, ctx)
    if res["band"] == "none" and used != text:  # the model did not help; try the user's own words too
        alt = eng.ask(text, ctx)
        if alt["band"] != "none":
            res = alt
    if res["band"] != "answer":
        _log_miss(text, ctx, res)
    return res


@app.post("/sense")
async def sense(req: Request):
    """Proactive hint for the current screen: what state it is in and what the user can do next."""
    ctx = _ctx((await req.json()).get("context"))
    dt, st = ctx.get("doctype"), ctx.get("state")
    if dt and not st:
        st = next((n["state"] for n in onto.of("state", dt) if n.get("initial")), "")
    hint = None
    if dt and st:
        acts = onto.next_actions(dt, st, ctx.get("roles"))
        if acts:
            hint = {"state": st, "next": [{"label": a["label"], "roles": a.get("roles", [])} for a in acts]}
    items = onto.checklist(dt, st, ctx.get("roles")) if dt and st else []
    err = eng.match_error(ctx["message"]) if ctx.get("message") else None
    return {"hint": hint, "state": st, "checklist": items, "error": eng.answer(err, 0.95, ctx, via="message") if err else None}


@app.get("/kb/coverage")
def coverage():
    return {"entries": len(onto.entries), "errors": onto.errors, "coverage": onto.coverage(),
            "by_status": {s: sum(1 for e in onto.entries.values() if e.status == s) for s in ("draft", "reviewed", "approved")}}


@app.get("/misses")
def misses():
    return list(recent)


@app.get("/widget.js")
def widget_js():
    return FileResponse(os.path.join(STATIC, "widget.js"), media_type="application/javascript",
                        headers={"Cache-Control": "no-cache"})


@app.get("/widget.css")
def widget_css():
    return FileResponse(os.path.join(STATIC, "widget.css"), media_type="text/css", headers={"Cache-Control": "no-cache"})
