"""Matcher with no language model: repairs spelling, narrows by screen context, ranks, answers from templates."""
import math
import re
from collections import Counter

HI, MID = 0.70, 0.35


def lev(a, b, cap=3):
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def stem(w):
    for suf in ("ations", "ation", "ingly", "ings", "ing", "edly", "ed", "ies", "es", "s", "ly"):
        if w.endswith(suf) and len(w) - len(suf) >= 3:
            return w[: -len(suf)] + ("y" if suf == "ies" else "")
    return w


def squash(w):
    """Collapse doubled letters and drop vowels after the first letter: 'aproval' and 'approvel' meet."""
    w = re.sub(r"(.)\1+", r"\1", w)
    return w[:1] + re.sub(r"[aeiou]", "", w[1:])


def trigrams(s):
    s = f"  {s} "
    return {s[i:i + 3] for i in range(len(s) - 2)}


class Engine:
    def __init__(self, onto):
        self.o = onto
        self.stop = set(onto.terms["stop"])
        self.map = onto.terms["map"]
        self.abbrev = onto.terms["abbrev"]
        self.ids = list(onto.entries)
        self._index()

    # ---- text handling
    def tokens(self, text):
        text = text.lower().replace("&", " and ")
        out = []
        for w in re.findall(r"[a-z0-9']+", text):
            w = w.replace("'", "")
            w = self.abbrev.get(w, w)
            for p in w.split():
                out.append(p)
        return out

    def norm(self, w):
        return stem(self.map.get(w, w))

    def _index(self):
        self.docs, self.df = {}, Counter()
        vocab = set()
        for i, e in self.o.entries.items():
            words = []
            for ph in e.phrases + [e.title]:
                words += [self.norm(w) for w in self.tokens(ph) if w not in self.stop]
            words += [self.norm(w) for w in self.tokens(e.summary) if w not in self.stop]
            self.docs[i] = Counter(words)
            for w in set(words):
                self.df[w] += 1
            vocab |= set(words)
        self.vocab = sorted(vocab)
        self.sq = {}
        for w in self.vocab:
            self.sq.setdefault(squash(w), []).append(w)
        self.tri = {i: [trigrams(" ".join(self.tokens(p))) for p in e.phrases + [e.title]] for i, e in self.o.entries.items()}
        self.n = len(self.ids)

    def repair(self, w):
        """Return the closest vocabulary word for a misspelled word, or the word itself."""
        if w in self.map:
            return self.map[w]
        s = stem(w)
        if s in self.df or len(w) < 4:
            return w
        best, bd = None, 99
        for c in self.sq.get(squash(s), []):
            return c
        cap = 1 if len(s) < 6 else 2
        for c in self.vocab:
            d = lev(s, c, cap)
            if d < bd:
                best, bd = c, d
        return best if best is not None and bd <= cap else w

    def clean(self, text):
        ws = [w for w in self.tokens(text) if w not in self.stop]
        return [self.norm(self.repair(w)) for w in ws]

    # ---- ranking
    def score(self, q, ctx, text):
        e_scores = {}
        qset = set(q)
        qtri = trigrams(" ".join(q)) if q else set()
        for i, e in self.o.entries.items():
            d = self.docs[i]
            s = 0.0
            tot = 0.0
            for w in qset:
                idf = math.log(1 + self.n / (1 + self.df.get(w, 0)))
                tot += idf
                if w in d:
                    s += idf
            base = s / tot if tot else 0.0
            tg = max((len(qtri & t) / max(1, len(qtri | t)) for t in self.tri[i]), default=0.0)
            sc = 0.8 * base + 0.2 * tg
            sc += self._context_boost(e, ctx) + self._intent_boost(e, text)
            e_scores[i] = sc
        return e_scores

    def _context_boost(self, e, ctx):
        b = 0.0
        dt = ctx.get("doctype")
        if e.doctype not in ("*", "") and dt:
            b += 0.10 if e.doctype == dt else -0.25
        fld = ctx.get("field")
        if fld and fld in e.fields:
            b += 0.25
        st = ctx.get("state")
        if st and st in e.states:
            b += 0.10
        roles = set(ctx.get("roles", []))
        if e.kind == "action" and e.roles:
            b += 0.05 if roles & set(e.roles) else -0.15
        return b

    _HOW = re.compile(r"\b(how|kaise|kese|steps?|way to|procedure)\b", re.I)
    _WHY = re.compile(r"\b(why|kyu|kyun|kyon|error|refus\w*|not working|not allowed|cannot|cant|can't|stuck|fail\w*)\b", re.I)
    _WHAT = re.compile(r"\b(what is|what does|meaning|matlab|kya hai)\b", re.I)

    _WHERE = re.compile(r"\b(where|kahan|kaha|status|progress|track)\b", re.I)

    def _intent_boost(self, e, text):
        b = 0.0
        if self._WHERE.search(text) and e.kind == "faq":
            b += 0.30
        if self._HOW.search(text) and e.kind in ("action", "task"):
            b += 0.15
        elif self._HOW.search(text) and e.kind in ("state", "rule", "error"):
            b -= 0.05
        if self._WHY.search(text) and e.kind in ("error", "rule"):
            b += 0.10
        if self._WHAT.search(text) and e.kind in ("state", "field", "term"):
            b += 0.10
        return b

    _DOWHAT = re.compile(r"(what (am i|should i|do i|to do|now|next|can i)|supposed to|now what|what next|next step|kya karna|kya karu|aage kya|ab kya|kaise shuru|where (do|to) (i )?start|how (do|to) (i )?start|help me (here|with this))", re.I)

    def guide(self, ctx):
        """Plain 'what do I do on this screen' answer from the screen, the status and the role."""
        dt = ctx.get("doctype")
        if not dt or not self.o.of("screen", dt):
            return None
        st = ctx.get("state") or next((n["state"] for n in self.o.of("state", dt) if n.get("initial")), "")
        roles = ctx.get("roles") or []
        meaning = next((n.get("meaning", "") for n in self.o.of("state", dt) if n["state"] == st), "")
        steps = []
        req = [n.get("label", n["fieldname"]) for n in self.o.of("field", dt) if n.get("required")]
        if ctx.get("is_new"):
            if req:
                steps.append("Fill the required fields: " + ", ".join(req) + ".")
            steps.append("Fill the other fields that apply, then press Save.")
        acts = self.o.next_actions(dt, st, roles)
        if acts:
            steps.append("After saving, use Actions to: " + "; ".join(a["label"] for a in acts) + ".")
        else:
            others = self.o.next_actions(dt, st, [])
            if others:
                steps.append("Nothing for your role to press here. Next step belongs to: " + "; ".join(sorted({r for a in others for r in a.get("roles", [])})) + ".")
            else:
                steps.append("Nothing more to do on this case.")
        say = f"This {dt} is {st or 'new'}." + (f" {meaning}" if meaning else "")
        return {"band": "answer", "confidence": 1.0, "id": "GUIDE", "title": "What to do on this screen", "kind": "guide",
                "say": say, "steps": steps, "rule": "", "example": "", "source": "Case workflow", "status": "draft", "via": "guide"}

    def ask(self, text, ctx=None):
        ctx = ctx or {}
        if self._DOWHAT.search(text):
            g = self.guide(ctx)
            if g:
                return g
        # 1) an error message the user just saw beats everything
        msg = ctx.get("message") or ""
        if msg and (not text.strip() or self._asks_about_message(text)):
            hit = self.match_error(msg)
            if hit:
                return self.answer(hit, 0.95, ctx, via="message")
        q = self.clean(text)
        if not q:
            return self.nothing(ctx)
        sc = self.score(q, ctx, text)
        top = sorted(sc.items(), key=lambda kv: -kv[1])[:3]
        i, s = top[0]
        if s >= HI:
            return self.answer(self.o.entries[i], s, ctx)
        if s >= MID:
            return {"band": "maybe", "confidence": round(min(s, 1.0), 2), "cleaned": " ".join(q),
                    "say": "Did you mean one of these?",
                    "options": [{"id": k, "title": self.o.entries[k].title} for k, v in top if v >= MID * 0.8]}
        return self.nothing(ctx, " ".join(q))

    _ASK = re.compile(r"\b(why|error|not allowed|cannot|cant|can't|refus|fail|problem|issue|kyu|kyun|nahi|nhi|stuck|wont|won't|unable)\b", re.I)

    def _asks_about_message(self, text):
        return bool(self._ASK.search(text))

    def match_error(self, msg):
        for e in self.o.entries.values():
            if e.kind == "error" and re.search(e.pattern, msg, re.I):
                return e
        return None

    def nothing(self, ctx, cleaned=""):
        ctx_topics = [e for e in self.o.entries.values() if e.kind in ("task", "faq") and e.doctype in ("*", ctx.get("doctype"))][:6]
        return {"band": "none", "confidence": 0.0, "cleaned": cleaned,
                "say": "I could not find that. Here is what I can help with on this screen.",
                "options": [{"id": e.id, "title": e.title} for e in ctx_topics], "miss": True}

    # ---- answer templates (fixed wording; nothing invented)
    def answer(self, e, conf, ctx, via="text"):
        parts = []
        if e.summary:
            parts.append(e.summary)
        if e.kind in ("state",):
            acts = self.o.next_actions(e.doctype, e.states[0], ctx.get("roles"))
            if acts:
                parts.append("Next: " + "; ".join(f"{a['label']} ({', '.join(a.get('roles', [])) or 'any user'})" for a in acts) + ".")
        if e.who and e.kind != "state":
            parts.append(f"Who: {e.who}.")
        out = {"band": "answer", "confidence": round(min(conf, 1.0), 2), "id": e.id, "title": e.title, "kind": e.kind,
               "say": " ".join(parts), "steps": e.steps, "rule": e.rule, "example": e.example,
               "source": e.source, "status": e.status, "via": via, "fields": e.fields}
        return out
