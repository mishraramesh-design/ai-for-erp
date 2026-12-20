"""The script the PoC video follows: chapters per persona, each a list of screens with call-outs.

The script is plain JSON so a person can edit it or upload their own. It is checked before a recording starts.
A step opens one page of the site as the chapter's persona, optionally runs a short snippet in that page (to create or
move a record), then shows the annotations: a top-left strip, numbered tags on page elements, a lower-third line and a
badge naming the next queue.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

DEFAULT_PATH = Path(__file__).with_name("pocvideo_default.json")
LOGIN = re.compile(r"^[a-z0-9][a-z0-9._-]{1,40}$")
MAX_CHAPTERS, MAX_STEPS, MAX_TAGS, MAX_TEXT, MAX_JS = 40, 60, 8, 300, 4000


class ScriptError(ValueError):
    pass


def _txt(v, what: str, limit: int = MAX_TEXT, required: bool = False) -> str:
    if v is None or v == "":
        if required:
            raise ScriptError(f"{what} is required")
        return ""
    if not isinstance(v, str) or len(v) > limit:
        raise ScriptError(f"{what} must be text of at most {limit} characters")
    return v


def validate(obj) -> dict:
    """Return a cleaned copy of the script or raise ScriptError naming the first problem."""
    if not isinstance(obj, dict):
        raise ScriptError("The script must be a JSON object with a list of chapters")
    chapters = obj.get("chapters")
    if not isinstance(chapters, list) or not chapters:
        raise ScriptError("The script needs at least one chapter")
    if len(chapters) > MAX_CHAPTERS:
        raise ScriptError(f"At most {MAX_CHAPTERS} chapters")
    out = {"title": _txt(obj.get("title"), "title", 120), "subtitle": _txt(obj.get("subtitle"), "subtitle", 200),
           "closing": _txt(obj.get("closing"), "closing", 120), "closing_sub": _txt(obj.get("closing_sub"), "closing_sub", 200), "chapters": []}
    for i, ch in enumerate(chapters, 1):
        if not isinstance(ch, dict):
            raise ScriptError(f"Chapter {i} must be an object")
        login = ch.get("persona")
        if not isinstance(login, str) or not LOGIN.match(login):
            raise ScriptError(f"Chapter {i}: persona must be a short login name such as depot.manager")
        steps = ch.get("steps")
        if not isinstance(steps, list) or not steps or len(steps) > MAX_STEPS:
            raise ScriptError(f"Chapter {i}: needs 1 to {MAX_STEPS} steps")
        cl = {"persona": login, "title": _txt(ch.get("title"), f"chapter {i} title", 120, True),
              "phone": bool(ch.get("phone")), "steps": []}
        for j, st in enumerate(steps, 1):
            where = f"Chapter {i} step {j}"
            if not isinstance(st, dict):
                raise ScriptError(f"{where} must be an object")
            path = st.get("path")
            if not isinstance(path, str) or not path.startswith("/") or path.startswith("//") or "://" in path or len(path) > 300:
                raise ScriptError(f"{where}: path must start with / and stay on the site")
            tags = st.get("tags") or []
            if not isinstance(tags, list) or len(tags) > MAX_TAGS:
                raise ScriptError(f"{where}: at most {MAX_TAGS} tags")
            ct = []
            for t in tags:
                if not isinstance(t, dict):
                    raise ScriptError(f"{where}: each tag needs a selector and text")
                ct.append({"selector": _txt(t.get("selector"), f"{where} tag selector", 200, True), "text": _txt(t.get("text"), f"{where} tag text", 120, True)})
            hold = st.get("hold", 5)
            if not isinstance(hold, (int, float)) or not 1 <= hold <= 30:
                raise ScriptError(f"{where}: hold must be 1 to 30 seconds")
            cl["steps"].append({"path": path, "strip": _txt(st.get("strip"), f"{where} strip", 160), "caption": _txt(st.get("caption"), f"{where} caption"),
                                "badge": _txt(st.get("badge"), f"{where} badge", 120), "tags": ct, "hold": float(hold),
                                "js": _txt(st.get("js"), f"{where} js", MAX_JS)})
        out["chapters"].append(cl)
    return out


def load_default() -> dict:
    return validate(json.loads(DEFAULT_PATH.read_text(encoding="utf-8")))
