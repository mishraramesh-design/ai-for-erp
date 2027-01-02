"""Optional local small-model layer. OFF unless HELPKIT_SLM_URL is set. Nothing depends on it.

Talks only to the URL you give it (an OpenAI-compatible server on your own VM). It is used for
one job: rewrite a messy question into a short clean one, before the same matcher runs.
The answer text never comes from the model.
"""
import json
import os
import urllib.request


def enabled():
    return bool(os.environ.get("HELPKIT_SLM_URL", "").strip())


def rewrite(text, timeout=8):
    """Return a cleaned question, or the original text on any problem."""
    url = os.environ.get("HELPKIT_SLM_URL", "").strip()
    if not url:
        return text
    body = json.dumps({
        "model": os.environ.get("HELPKIT_SLM_MODEL", "local"),
        "temperature": 0,
        "max_tokens": 40,
        "messages": [
            {"role": "system", "content": "Rewrite the user's text as one short, clear English question about an ERP screen. Output only the question."},
            {"role": "user", "content": text[:300]},
        ],
    }).encode()
    try:
        req = urllib.request.Request(url.rstrip("/") + "/v1/chat/completions", body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.load(r)["choices"][0]["message"]["content"].strip()
        return out if 2 <= len(out) <= 300 else text
    except Exception:
        return text
