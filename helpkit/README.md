# helpkit

A floating help button for the ERP desk. It knows which screen, status and role the user is on, explains refusals, and answers
questions typed in poor English or Hinglish. **No language model, no internet, no GPU needed.**

## How it works
- `kb/` is the knowledge base: typed YAML entries (screen, state, action, rule, error, task, faq) with links between them. Every entry names its source and a status (draft, reviewed, approved). Loading fails CI if a link is broken or an entry has too few example phrases.
- `helpkit/engine.py` repairs spelling, maps Hinglish and synonyms, narrows by screen context, ranks, and answers from fixed templates. Low confidence shows "Did you mean" or a topic list, never a guess. Unanswered questions go to `/data/misses.jsonl` for the BA.
- `static/widget.js` runs in the browser and sends only flags (screen type, status, roles, field name, last refusal text), never field values.
- `proxy/` adds the widget to ERP pages and serves the helper from the same address. The helper holds no ERP credentials.

## Air-gap rules (checked in CI)
- No CDN, fonts or external URLs in shipped files (test scans them).
- Pinned dependencies, no install at run time, no telemetry.
- CI starts the image with `--network none` and calls `/health`.
- Move to an isolated site with `docker save` / `docker load`:
  `docker save mishramesh/ai-for-erp:helpkit-latest mishramesh/ai-for-erp:helpkit-proxy-latest | gzip > helpkit.tar.gz`

## Optional local small model (off by default)
Set `HELPKIT_SLM_URL` to an OpenAI-compatible server on your own VM. It only rewrites a messy question into a clean one before
the same matcher runs. Answer text never comes from the model. If the server is down or slow, helpkit behaves as without it.
Test: `python -m pytest` (covers off, on and failing).

## Status
The Case knowledge in `kb/case/` was read from the real Case screen, workflow (Case Approval) and scripts on the dev site on 2027-01-02. Help text is status draft until the BA reviews it.
Extend `tests/phrases.yaml` with real messy phrases; CI must keep at least 75 percent first-answer accuracy.
