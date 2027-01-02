/* helpkit widget: floating help button for the ERP desk. No external files, no tracking.
   Reads only: the screen type, the workflow status, the user's roles, the field in focus, the last refusal text.
   Never reads or sends field values. */
(function () {
  if (window.__helpkit) return; window.__helpkit = 1;
  var BASE = (document.currentScript && document.currentScript.src || "").replace(/widget\.js.*$/, "") || "/helpkit/";
  var last = { message: "", field: "" };

  function ctx() {
    var c = { roles: (window.frappe && frappe.user_roles) || [], message: last.message, field: last.field };
    try {
      var r = frappe.get_route();
      if (r && r[0] === "Form") {
        c.doctype = r[1];
        if (window.cur_frm && cur_frm.doc) { c.state = cur_frm.doc.workflow_state || ""; c.is_new = !!cur_frm.is_new(); }
      } else if (r && r[0] === "List") c.doctype = r[1];
    } catch (e) {}
    return c;
  }
  function post(path, body) {
    return fetch(BASE + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }).then(function (r) { return r.json(); });
  }
  function el(t, cls, txt) { var n = document.createElement(t); if (cls) n.className = cls; if (txt != null) n.textContent = txt; return n; }

  var css = document.createElement("link"); css.rel = "stylesheet"; css.href = BASE + "widget.css"; document.head.appendChild(css);
  var btn = el("button", "hk-btn", "?"); btn.title = "Help"; btn.setAttribute("aria-label", "Open help");
  var panel = el("div", "hk-panel"); panel.hidden = true;
  var head = el("div", "hk-head", "Help for this screen"); var x = el("button", "hk-x", "×"); x.setAttribute("aria-label", "Close help"); head.appendChild(x);
  var body = el("div", "hk-body"); var form = el("form", "hk-form"); var inp = el("input"); inp.placeholder = "Type your question in your own words"; inp.setAttribute("aria-label", "Your question");
  var go = el("button", "hk-go", "Ask"); go.type = "submit"; form.appendChild(inp); form.appendChild(go);
  panel.appendChild(head); panel.appendChild(body); panel.appendChild(form); document.body.appendChild(btn); document.body.appendChild(panel);

  function bubble(who, node) { var b = el("div", "hk-msg hk-" + who); b.appendChild(node); body.appendChild(b); body.scrollTop = body.scrollHeight; }
  function render(res) {
    var w = el("div");
    if (res.title && res.band === "answer") w.appendChild(el("div", "hk-title", res.title));
    if (res.say) w.appendChild(el("div", "hk-say", res.say));
    if (res.steps && res.steps.length) { var ol = el("ol"); res.steps.forEach(function (s) { ol.appendChild(el("li", null, s)); }); w.appendChild(ol); }
    if (res.rule) w.appendChild(el("div", "hk-rule", "Rule: " + res.rule));
    if (res.example) w.appendChild(el("div", "hk-ex", "Example: " + res.example));
    if (res.options) res.options.forEach(function (o) {
      var b = el("button", "hk-opt", o.title); b.type = "button";
      b.onclick = function () { ask(o.title, true); }; w.appendChild(b);
    });
    if (res.status === "draft") w.appendChild(el("div", "hk-draft", "Draft help text, not yet approved."));
    bubble("bot", w);
  }
  function ask(text, fromOption) {
    if (!fromOption && !text.trim() && !last.message) return;
    bubble("me", el("span", null, text || "(my last error)"));
    post("ask", { text: text, context: ctx() }).then(render).catch(function () { bubble("bot", el("span", null, "Help is not reachable right now.")); });
  }
  function toggle(open) { panel.hidden = !open; if (open) { inp.focus(); if (!body.childNodes.length) greet(); } }
  function greet() {
    post("sense", { context: ctx() }).then(function (s) {
      var w = el("div");
      if (s.error) { w.appendChild(el("div", "hk-say", "You just got a message. " + s.error.say)); (s.error.steps || []).forEach(function (t) { w.appendChild(el("div", "hk-say", "→ " + t)); }); }
      else if (s.hint) w.appendChild(el("div", "hk-say", "This record is " + s.hint.state + ". You can: " + s.hint.next.map(function (n) { return n.label; }).join(", ") + ". Ask me \"what do I do here?\" for the steps."));
      else w.appendChild(el("div", "hk-say", "Ask me anything about this screen."));
      bubble("bot", w);
    }).catch(function () {});
  }
  btn.onclick = function () { toggle(panel.hidden); }; x.onclick = function () { toggle(false); };
  form.onsubmit = function (e) { e.preventDefault(); var t = inp.value; inp.value = ""; ask(t); };

  document.addEventListener("focusin", function (e) {
    var f = e.target.closest && e.target.closest("[data-fieldname]"); if (f) last.field = f.getAttribute("data-fieldname");
  });
  function hook() {
    if (!window.frappe || !frappe.msgprint || frappe.__hk) return setTimeout(hook, 1500);
    frappe.__hk = 1; var orig = frappe.msgprint;
    frappe.msgprint = function (m) {
      try { var t = typeof m === "string" ? m : (m && (m.message || m.title)) || ""; last.message = String(t).replace(/<[^>]+>/g, " ").slice(0, 300); btn.classList.add("hk-pulse"); } catch (e) {}
      return orig.apply(this, arguments);
    };
    if (frappe.router && frappe.router.on) frappe.router.on("change", function () { last.message = ""; btn.classList.remove("hk-pulse"); });
  }
  hook();
})();
