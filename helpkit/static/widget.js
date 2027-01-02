/* helpkit widget v2: docked guide panel for the ERP desk. No external files, no tracking.
   Reads only: screen type, workflow status, roles, whether the form is new or saved, which required fields are filled (yes/no),
   the field in focus, and the last refusal text. Never sends field values. */
(function () {
  if (window.__helpkit) return; window.__helpkit = 1;
  var BASE = (document.currentScript && document.currentScript.src || "").replace(/widget\.js.*$/, "") || "/helpkit/";
  var last = { message: "", field: "" }, cl = { key: "", items: [], state: "" }, open = true;
  try { open = localStorage.getItem("hk_open") !== "0"; } catch (e) {}

  function frm() { return window.cur_frm && cur_frm.doc ? cur_frm : null; }
  function ctx() {
    var c = { roles: (window.frappe && frappe.user_roles) || [], message: last.message, field: last.field };
    try {
      var r = frappe.get_route();
      if (r && r[0] === "Form") { c.doctype = r[1]; var f = frm(); if (f) { c.state = f.doc.workflow_state || ""; c.is_new = !!f.is_new(); } }
      else if (r && r[0] === "List") c.doctype = r[1];
    } catch (e) {}
    return c;
  }
  function post(path, body) { return fetch(BASE + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then(function (r) { return r.json(); }); }
  function el(t, cls, txt) { var n = document.createElement(t); if (cls) n.className = cls; if (txt != null) n.textContent = txt; return n; }

  var css = document.createElement("link"); css.rel = "stylesheet"; css.href = BASE + "widget.css"; document.head.appendChild(css);
  var tab = el("button", "hk-tab", "HELP"); tab.setAttribute("aria-label", "Open help");
  var panel = el("aside", "hk-panel"); panel.setAttribute("aria-label", "Help for this screen");
  var head = el("div", "hk-head"); head.appendChild(el("span", null, "Help for this screen"));
  var x = el("button", "hk-x", "Hide"); x.setAttribute("aria-label", "Hide help"); head.appendChild(x);
  var next = el("div", "hk-next"); next.setAttribute("aria-live", "polite");
  var list = el("ol", "hk-list");
  var body = el("div", "hk-body");
  var form = el("form", "hk-form"); var inp = el("input"); inp.placeholder = "Stuck? Type your question here"; inp.setAttribute("aria-label", "Your question");
  var go = el("button", "hk-go", "Ask"); go.type = "submit"; form.appendChild(inp); form.appendChild(go);
  [head, next, list, body, form].forEach(function (n) { panel.appendChild(n); });
  document.body.appendChild(tab); document.body.appendChild(panel);

  function show(o) {
    open = o; panel.hidden = !o; tab.hidden = o; document.documentElement.classList.toggle("hk-open", o);
    try { localStorage.setItem("hk_open", o ? "1" : "0"); } catch (e) {}
  }
  x.onclick = function () { show(false); }; tab.onclick = function () { show(true); };

  // ---- checklist
  function done(it) {
    var f = frm(); if (!f) return false;
    if (it.done === "filled" || it.done === "optional") return !!(it.field && f.doc[it.field]);
    if (it.done === "saved") return !f.is_new() && !(f.is_dirty && f.is_dirty());
    return false;
  }
  function highlight(it) {
    var target = null;
    if (it.action) {
      var bs = document.querySelectorAll(".page-actions button, .page-actions .btn");
      for (var i = 0; i < bs.length; i++) if (/^\s*actions\s*$/i.test(bs[i].textContent)) target = bs[i];
    }
    if (!target && it.field) target = document.querySelector('[data-fieldname="' + it.field + '"]');
    if (!target && it.done === "saved") target = document.querySelector(".page-actions .primary-action");
    if (!target) return;
    target.scrollIntoView({ block: "center", behavior: "smooth" }); target.classList.add("hk-hl");
    setTimeout(function () { target.classList.remove("hk-hl"); }, 3500);
  }
  function draw() {
    list.textContent = ""; var cur = null;
    cl.items.forEach(function (it, i) {
      var d = done(it), waiting = !!it.waiting_for;
      if (!d && !waiting && it.done !== "optional" && !cur) cur = it;
      var li = el("li", "hk-item" + (d ? " hk-done" : "") + (cur === it ? " hk-cur" : ""));
      var b = el("button", null, it.label); b.type = "button"; b.onclick = function () { highlight(it); };
      li.appendChild(el("span", "hk-box", d ? "✓" : String(i + 1))); li.appendChild(b);
      if (it.done === "optional") li.appendChild(el("span", "hk-tag", "optional"));
      if (waiting) li.appendChild(el("span", "hk-tag", "waiting for " + it.waiting_for));
      list.appendChild(li);
    });
    if (!cl.items.length) next.textContent = cl.state === "Closed" ? "This case is closed. Nothing more to do." : "Ask me anything about this screen.";
    else if (cur) { next.textContent = ""; next.appendChild(el("small", null, "YOUR NEXT STEP")); next.appendChild(el("div", "hk-step", cur.label)); }
    else if (cl.items.some(function (i) { return i.waiting_for; })) next.textContent = "Waiting for " + cl.items.filter(function (i) { return i.waiting_for; })[0].waiting_for + ". Nothing for you to press now.";
    else next.textContent = "You have done everything on this list.";
  }
  function refresh(force) {
    var c = ctx(), key = [c.doctype, c.state, c.is_new, c.roles.length].join("|");
    if (!c.doctype) { cl = { key: "", items: [], state: "" }; list.textContent = ""; next.textContent = "Open a screen and I will guide you."; return; }
    if (key === cl.key && !force) return draw();
    cl.key = key;
    post("sense", { context: c }).then(function (s) { cl.items = s.checklist || []; cl.state = s.state || c.state; draw(); showError(s.error); }).catch(function () {});
  }
  setInterval(function () { refresh(false); }, 900);

  // ---- refusals shown at the field
  function showError(er) {
    document.querySelectorAll(".hk-errtag").forEach(function (n) { n.remove(); });
    if (!er) return;
    (er.fields || []).forEach(function (f) {
      var t = document.querySelector('[data-fieldname="' + f + '"]'); if (!t) return;
      var m = el("div", "hk-errtag", "Help: " + (er.steps && er.steps[0] || er.say)); t.appendChild(m);
    });
    bubble("bot", renderNode(er, true));
    if (!open) show(true);
  }

  // ---- answers
  function bubble(who, node) { var b = el("div", "hk-msg hk-" + who); b.appendChild(node); body.appendChild(b); body.scrollTop = body.scrollHeight; }
  function renderNode(res, isErr) {
    var w = el("div");
    if (isErr) w.appendChild(el("div", "hk-title", "You just got a message"));
    else if (res.title && res.band === "answer") w.appendChild(el("div", "hk-title", res.title));
    if (res.say) w.appendChild(el("div", "hk-say", res.say));
    if (res.steps && res.steps.length) { var ol = el("ol"); res.steps.forEach(function (s) { ol.appendChild(el("li", null, s)); }); w.appendChild(ol); }
    if (res.rule) w.appendChild(el("div", "hk-rule", "Rule: " + res.rule));
    if (res.example) w.appendChild(el("div", "hk-ex", "Example: " + res.example));
    (res.options || []).forEach(function (o) { var b = el("button", "hk-opt", o.title); b.type = "button"; b.onclick = function () { ask(o.title); }; w.appendChild(b); });
    if (res.status === "draft") w.appendChild(el("div", "hk-draft", "Draft help text, not yet approved."));
    return w;
  }
  function ask(text) {
    if (!text.trim()) return;
    bubble("me", el("span", null, text));
    post("ask", { text: text, context: ctx() }).then(function (r) { bubble("bot", renderNode(r)); }).catch(function () { bubble("bot", el("span", null, "Help is not reachable right now.")); });
  }
  form.onsubmit = function (e) { e.preventDefault(); var t = inp.value; inp.value = ""; ask(t); };

  document.addEventListener("focusin", function (e) { var f = e.target.closest && e.target.closest("[data-fieldname]"); if (f) last.field = f.getAttribute("data-fieldname"); });
  function hook() {
    if (!window.frappe || !frappe.msgprint || frappe.__hk) return setTimeout(hook, 1500);
    frappe.__hk = 1; var orig = frappe.msgprint;
    frappe.msgprint = function (m) {
      try { var t = typeof m === "string" ? m : (m && (m.message || m.title)) || ""; last.message = String(t).replace(/<[^>]+>/g, " ").slice(0, 300);
        post("sense", { context: ctx() }).then(function (s) { showError(s.error); }).catch(function () {}); } catch (e) {}
      return orig.apply(this, arguments);
    };
    if (frappe.router && frappe.router.on) frappe.router.on("change", function () { last.message = ""; document.querySelectorAll(".hk-errtag").forEach(function (n) { n.remove(); }); setTimeout(function () { refresh(true); }, 400); });
  }
  hook(); show(open); refresh(true);
})();
