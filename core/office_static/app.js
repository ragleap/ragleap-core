"use strict";
(() => {
  const root = document.getElementById("app");
  // One-click login link: /office#key=... stores the key for this tab and removes it from the
  // address bar. A URL fragment is never sent to the server.
  const linkKey = (() => {
    const m = location.hash.match(/^#key=([A-Za-z0-9._~%-]+)$/);
    if (!m) return "";
    try { return decodeURIComponent(m[1]); } catch (e) { return ""; }
  })();
  // Single sign-on: the server sends the person back as /office#session=rls_... or /office#sso_error=... A session works like
  // a key (same header): it is kept for this tab only and removed from the address bar. The error is shown as plain text.
  const ssoSession = (() => { const m = location.hash.match(/^#session=(rls_[A-Za-z0-9_-]{20,120})$/); return m ? m[1] : ""; })();
  const ssoError = (() => {
    const m = location.hash.match(/^#sso_error=([A-Za-z0-9._~%-]{1,600})$/);
    if (!m) return "";
    try { return decodeURIComponent(m[1]).slice(0, 200); } catch (e) { return "Sign-in failed."; }
  })();
  if (linkKey || ssoSession || ssoError) {
    if (linkKey) sessionStorage.setItem("ragleap_key", linkKey);
    if (ssoSession) sessionStorage.setItem("ragleap_key", ssoSession);
    history.replaceState(null, "", location.pathname + location.search);
  }
  let key = sessionStorage.getItem("ragleap_key") || "";
  let tab = "overview";
  let timer = null;
  let armed = false;
  let view = null;
  let stamp = null;
  let me = null;
  let newKey = null;
  let userFormEl = null;
  let userListEl = null;
  let userBannerEl = null;
  let userMsgEl = null;
  let tenantFormEl = null;
  let tenantListEl = null;
  let tenantResultEl = null;
  let tenantMsgEl = null;
  let tenantResult = null;
  let ssoEnabled = null;
  let ssoLoginUrl = "";
  let ssoErrorLeft = !!ssoError;
  const tabButtons = {};
  const expanded = new Set();
  const TABS = [["setup", "Setup"], ["overview", "Overview"], ["approvals", "Approvals"], ["employees", "Employees"], ["tasks", "Tasks"], ["documents", "Documents"], ["files", "Files"], ["skills", "Skills"], ["memory", "Memory"], ["writing", "Writing"], ["sales", "Sales"], ["proactive", "Proactive"], ["sources", "Connectors"], ["runs", "Agent runs"], ["log", "Activity"], ["settings", "Settings"], ["audit", "Audit"], ["users", "Users"], ["tenants", "Tenants"]];
  // The lowest role that can use each tab (the server enforces the same rules in core/permissions.py).
  const RANK = { viewer: 0, operator: 1, admin: 2, owner: 3 };
  const TAB_ROLE = { setup: "admin", overview: "viewer", approvals: "operator", employees: "viewer", tasks: "operator", documents: "viewer",
    files: "viewer", skills: "admin", memory: "admin", writing: "operator", sales: "admin", proactive: "viewer", sources: "operator", runs: "operator", log: "operator", settings: "admin", audit: "admin", users: "owner", tenants: "owner" };
  // An older server without /me shows the tabs it always had, and no Audit or Users tab.
  // The Tenants tab is for the operator only: the owner of the default tenant, on a server in multi-tenant mode (the server sends both in /me).
  const canSee = (id) => (me ? RANK[me.role] >= RANK[TAB_ROLE[id]] && (id !== "tenants" || (me.multi_tenant === true && me.tenant === "default"))
    : id !== "audit" && id !== "users" && id !== "tenants");

  // All dynamic text goes in as text nodes; nothing here ever builds HTML from data.
  const add = (el, kid) => {
    if (kid === null || kid === undefined || kid === false) return;
    if (Array.isArray(kid)) { kid.forEach((k) => add(el, k)); return; }
    el.appendChild(kid.nodeType ? kid : document.createTextNode(String(kid)));
  };
  const h = (tag, props, ...kids) => {
    const el = document.createElement(tag);
    Object.entries(props || {}).forEach(([k, v]) => {
      if (k === "class") el.className = v;
      else if (k === "on") Object.entries(v).forEach(([ev, fn]) => el.addEventListener(ev, fn));
      else if (k === "disabled") el.disabled = !!v;
      else if (k === "value") el.value = String(v);
      else if (["type", "placeholder", "title", "autocomplete", "rows", "maxlength", "accept"].includes(k)) el.setAttribute(k, String(v));
    });
    kids.forEach((kid) => add(el, kid));
    return el;
  };
  const clip = (text, n) => { const s = String(text === null || text === undefined ? "" : text); return s.length > n ? s.slice(0, n) + " ..." : s; };
  const ago = (iso) => {
    if (!iso) return "never";
    const s = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000));
    if (s < 90) return s + "s ago";
    if (s < 5400) return Math.round(s / 60) + " min ago";
    if (s < 129600) return Math.round(s / 3600) + " h ago";
    return Math.round(s / 86400) + " d ago";
  };
  const when = (iso) => (iso ? new Date(iso).toLocaleString() : "-");
  const num = (n) => Number(n || 0).toLocaleString();
  const toggle = (id) => { if (expanded.has(id)) expanded.delete(id); else expanded.add(id); refresh(); };

  const api = async (method, path, body) => {
    const init = { method, cache: "no-store", headers: { "x-api-key": key } };
    if (body !== undefined) { init.headers["Content-Type"] = "application/json"; init.body = JSON.stringify(body); }
    const res = await fetch(path, init);
    if (res.status === 401) { lock("That key was not accepted."); throw new Error("unauthorized"); }
    let data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    if (!res.ok) throw new Error((data && data.detail) || ("Request failed (" + res.status + ")"));
    return data;
  };

  const lock = (msg) => {
    if (msg === "That key was not accepted." && key.startsWith("rls_")) msg = "Your sign-in session ended. Please sign in again.";
    key = "";
    taskFormEl = null;
    boardEl = null;
    proFormEl = null;
    proListEl = null;
    srcFormEl = null;
    srcListEl = null;
    settingsEl = null;
    me = null;
    newKey = null;
    userFormEl = null;
    userListEl = null;
    userBannerEl = null;
    sessionStorage.removeItem("ragleap_key");
    if (timer) { clearInterval(timer); timer = null; }
    showLogin(msg);
  };

  // Is single sign-on set up on this server? The answer is public (the person has no key yet) and asked once.
  const loadSso = async () => {
    if (ssoEnabled !== null) return ssoEnabled;
    ssoEnabled = false;
    try {
      const res = await fetch("/auth/config", { cache: "no-store" });
      const d = res.ok ? await res.json() : null;
      if (d && d.sso === true && typeof d.login_url === "string" && d.login_url.startsWith("/auth/")) { ssoEnabled = true; ssoLoginUrl = d.login_url; }
    } catch (e) { ssoEnabled = false; }
    return ssoEnabled;
  };
  const signOut = async () => {
    try { await fetch("/auth/logout", { method: "POST", cache: "no-store", headers: { "x-api-key": key } }); } catch (e) { /* the session also ends by itself */ }
    lock("You are signed out.");
  };

  const showLogin = (msg) => {
    root.replaceChildren();
    const input = h("input", { type: "password", placeholder: "API key", autocomplete: "off" });
    const go = () => { key = input.value.trim(); if (!key) return; sessionStorage.setItem("ragleap_key", key); start(); };
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
    const ssoBox = h("div", null);
    const note = msg || (ssoErrorLeft ? ssoError : "");
    ssoErrorLeft = false;
    const noteEl = note ? h("p", { class: "err" }) : null;
    if (noteEl) noteEl.textContent = note;          // the message may come from the address bar: set as text, never as markup
    add(root, h("section", { class: "login" },
      h("h1", null, "RagLeap AI Office"),
      h("p", null, "Enter the API key for this server. It stays in this browser tab only."),
      input,
      h("button", { type: "button", on: { click: go } }, "Open"),
      ssoBox,
      noteEl));
    input.focus();
    loadSso().then((on) => {
      if (on && ssoBox.isConnected) ssoBox.replaceChildren(h("button", { type: "button", on: { click: () => location.assign(ssoLoginUrl) } }, "Sign in with SSO"));
    });
  };

  const stat = (label, value, sub, warn) => h("div", { class: "card" + (warn ? " warn" : "") },
    h("div", { class: "lab" }, label), h("div", { class: "big" }, value), sub ? h("div", { class: "sub" }, sub) : null);
  const counts = (o) => { const k = Object.keys(o || {}); return k.length ? k.map((s) => s + " " + o[s]).join(" / ") : "none"; };

  const renderOverview = (ov) => {
    const a = ov.autonomy || {};
    const t = ov.triggers || {};
    const r = ov.roles || {};
    const u = ov.usage || {};
    return h("div", { class: "grid" },
      stat("Waiting for approval", ov.pending_approvals || 0, a.approval_target_set ? "you get a Telegram ping" : "no approval ping set up", (ov.pending_approvals || 0) > 0),
      stat("Autonomy mode", a.mode || "?", a.mode === "full" ? "actions run WITHOUT asking" : (a.mode === "off" ? "actions are skipped" : "actions wait for you"), a.mode === "full"),
      stat("AI employees", r.active || 0, "of " + (r.total || 0) + " roles"),
      stat("Agent runs", counts(ov.runs), ""),
      stat("Tasks", counts(ov.tasks), ""),
      stat("Triggers", (t.active || 0) + " active", t.next_run_at ? "next " + when(t.next_run_at) : "none scheduled"),
      stat("Tokens today", num(u.day_tokens), "this month " + num(u.month_tokens)));
  };

  const approvalButton = (label, kind, path, msg) => {
    const b = h("button", { type: "button", class: kind }, label);
    let timeout = null;
    b.addEventListener("click", async () => {
      if (!b.dataset.armed) {
        b.dataset.armed = "1";
        armed = true;
        b.textContent = "Click again to confirm";
        timeout = setTimeout(() => { delete b.dataset.armed; b.textContent = label; armed = false; }, 6000);
        return;
      }
      clearTimeout(timeout);
      armed = false;
      b.disabled = true;
      try {
        const r = await api("POST", path);
        msg.textContent = r.result || (Array.isArray(r.cancelled) ? cancelText(r) : "Done.");
        setTimeout(refresh, 800);
      } catch (e) {
        msg.textContent = "Failed: " + clip(e.message, 120);
        b.disabled = false;
      }
    });
    return b;
  };

  const approvalCard = (p) => {
    const msg = h("span", { class: "sub" }, "");
    const base = "/autonomy/pending/" + encodeURIComponent(p.action_id);
    return h("article", { class: "item" },
      h("div", { class: "row" }, h("strong", null, p.action_type), p.role ? h("span", { class: "tag" }, p.role) : null,
        h("span", { class: "tag" }, p.channel), h("span", { class: "sub" }, ago(p.created_at))),
      p.target ? h("div", { class: "sub" }, "target: " + clip(p.target, 200)) : null,
      h("pre", null, p.display || p.content),
      h("div", { class: "row" }, approvalButton("Approve", "ok", base + "/approve", msg),
        approvalButton("Reject", "bad", base + "/reject", msg), msg));
  };
  const renderApprovals = (items) => (items.length
    ? h("div", { class: "list" }, items.map(approvalCard))
    : h("p", { class: "empty" }, "Nothing is waiting for approval."));

  // runsHelpers:begin
  // Runs come newest first. A run whose parent is in the list is shown under its parent; any other run is shown on its own.
  const groupRuns = (runs) => {
    const list = Array.isArray(runs) ? runs : [];
    const ids = new Set(list.map((r) => r.id));
    const kids = new Map();
    const top = [];
    list.forEach((r) => {
      if (r.parent_id && r.parent_id !== r.id && ids.has(r.parent_id)) {
        if (!kids.has(r.parent_id)) kids.set(r.parent_id, []);
        kids.get(r.parent_id).push(r);
      } else {
        top.push(r);
      }
    });
    kids.forEach((l) => l.sort((a, b) => String(a.created_at).localeCompare(String(b.created_at))));
    return { top, kids };
  };
  const cancelText = (r) => {
    const a = (r.cancelled || []).length;
    const b = (r.stopping || []).length;
    if (!a && !b) return "Nothing to cancel: the run had already finished.";
    return "Cancelled " + a + " run(s)" + (b ? ", " + b + " still stopping" : "") + ".";
  };
  // runsHelpers:end

  const runCard = (r, kidsMap, level) => {
    const isOpen = expanded.has(r.id);
    const kids = (kidsMap && kidsMap.get(r.id)) || [];
    const live = r.status === "running" || r.status === "waiting_approval";
    const statusClass = r.status === "done" ? "ok" : (r.status === "waiting_approval" ? "warn" : (r.status === "running" || r.status === "cancelled" ? "" : "bad"));
    const msg = h("span", { class: "sub" }, "");
    const body = isOpen ? h("div", null,
      r.summary ? h("p", null, r.summary) : null,
      (r.steps || []).map((s, i) => h("div", { class: "step" },
        h("div", { class: "row" }, h("strong", null, (i + 1) + ". " + s.tool), h("span", { class: "tag" }, s.status),
          s.forced_approval ? h("span", { class: "tag warn" }, "approval forced") : null),
        s.target ? h("div", { class: "sub" }, clip(s.target, 200)) : null,
        s.child_run_id ? h("div", { class: "sub" }, "sub-agent run " + String(s.child_run_id).slice(0, 8)) : null,
        s.observation ? h("pre", null, s.observation) : null))) : null;
    return h("article", { class: "item" },
      h("div", { class: "row click", on: { click: () => toggle(r.id) } },
        h("strong", null, clip(r.query, 90)), h("span", { class: "tag " + statusClass }, r.status),
        r.parent_id ? h("span", { class: "tag" }, "sub-agent" + (r.role ? " " + clip(r.role, 40) : "")) : null,
        kids.length ? h("span", { class: "tag" }, kids.length + " sub-agent" + (kids.length === 1 ? "" : "s")) : null,
        r.tainted ? h("span", { class: "tag warn" }, "saw web content") : null,
        r.status === "running" && r.cancel_requested ? h("span", { class: "tag warn" }, "stopping") : null,
        h("span", { class: "sub" }, (r.steps || []).length + " step(s), " + ago(r.updated_at))),
      live && !r.cancel_requested ? h("div", { class: "row" }, approvalButton("Cancel run", "bad", "/agent-runs/" + encodeURIComponent(r.id) + "/cancel", msg), msg) : null,
      body,
      kids.length && (level || 0) < 4 ? h("div", { class: "children" }, kids.map((k) => runCard(k, kidsMap, (level || 0) + 1))) : null);
  };
  const renderRuns = (runs) => {
    const g = groupRuns(runs);
    return g.top.length ? h("div", { class: "list" }, g.top.map((r) => runCard(r, g.kids, 0))) : h("p", { class: "empty" }, "No agent runs yet.");
  };

  const logCard = (r) => {
    const id = "log" + r.id;
    const isOpen = expanded.has(id);
    return h("article", { class: "item" },
      h("div", { class: "row click", on: { click: () => toggle(id) } },
        h("strong", null, r.action_type), r.role ? h("span", { class: "tag" }, r.role) : null,
        h("span", { class: "tag " + (r.approved ? "ok" : "bad") }, r.approved ? "approved" : "rejected"),
        h("span", { class: "sub" }, when(r.created_at))),
      h("div", { class: "sub" }, clip(r.result, isOpen ? 4000 : 140)),
      r.decided_by ? h("div", { class: "sub" }, (r.approved ? "approved" : "rejected") + " by " + clip(r.decided_by, 80) + (r.decided_by_role ? " (" + r.decided_by_role + ")" : "")) : null,
      isOpen ? h("pre", null, r.content) : null);
  };
  const renderLog = (rows) => (rows.length ? h("div", { class: "list" }, rows.map(logCard)) : h("p", { class: "empty" }, "No actions logged yet."));

  const meter = (used, limit) => (limit > 0 ? Math.min(100, Math.round((used * 100) / limit)) + "% of " + num(limit) : "no cap");
  const roleCard = (r) => {
    const id = "role" + r.role;
    const isOpen = expanded.has(id);
    return h("article", { class: "item" },
      h("div", { class: "row click", on: { click: () => toggle(id) } },
        h("strong", null, r.display_name || r.role),
        r.sensitive ? h("span", { class: "tag warn" }, "sensitive") : null,
        h("span", { class: "tag " + (r.is_active ? "ok" : "bad") }, r.is_active ? "active" : "off"),
        r.open_tasks ? h("span", { class: "tag" }, r.open_tasks + " open task(s)") : null,
        h("span", { class: "sub" }, "today " + num(r.day_used) + " | month " + num(r.month_used))),
      isOpen ? h("div", null,
        r.skills_summary ? h("p", null, r.skills_summary) : null,
        h("div", { class: "sub" }, "skills: " + ((r.skill_tags || []).join(", ") || "none")),
        h("div", { class: "sub" }, "channels: " + ((r.channels || []).join(", ") || "none")),
        h("div", { class: "sub" }, "daily budget: " + meter(r.day_used, r.day_limit) + " | monthly: " + meter(r.month_used, r.month_limit)),
        h("div", { class: "sub" }, "last learned: " + (r.last_learned_at ? when(r.last_learned_at) : "never"))) : null);
  };
  // ---- Review panel: four roles that check each other's work. Install adds only the roles that are missing (admin) ----
  const PANEL_ROLES = ["researcher", "critic", "judge", "panel_chair"];
  const panelCard = (org) => {
    const have = new Set();
    (org.departments || []).forEach((d) => (d.roles || []).forEach((r) => have.add(r.role)));
    const missing = PANEL_ROLES.filter((r) => !have.has(r));
    const msg = h("span", { class: "sub" }, "");
    const install = confirmButton("Install the missing roles", "ok", async () => {
      try {
        const d = await api("POST", "/review-panel/install", {});
        const made = Object.keys(d.roles || {}).filter((k) => d.roles[k] === "created");
        msg.textContent = made.length ? "Installed: " + made.join(", ") + "." : "Nothing to install.";
        refresh();
      } catch (e) { if (String(e.message) !== "unauthorized") msg.textContent = "Failed: " + clip(e.message, 100); }
      });
    return h("div", { class: "card" },
      h("div", { class: "row" }, h("strong", null, "Review panel"),
        PANEL_ROLES.map((r) => h("span", { class: "tag " + (have.has(r) ? "ok" : "warn") }, r + (have.has(r) ? "" : " (not installed)")))),
      h("div", { class: "sub" }, "A researcher answers, a critic attacks the answer and a judge decides what survives, one after another, led by a panel chair. It works only when sub-agents are on (SUBAGENTS_ENABLED, set on the server). Every action still goes through the approval gate."),
      !missing.length ? h("div", { class: "sub" }, "All four roles are installed.")
        : (me && RANK[me.role] >= RANK.admin ? h("div", { class: "row" }, install, msg, h("span", { class: "sub" }, "Never changes a role that exists."))
          : h("div", { class: "sub" }, "An admin can install the missing roles.")));
  };

  const renderOrg = (org) => h("div", { class: "list" },
    h("div", { class: "card" },
      h("div", { class: "row" }, h("strong", null, "You (owner)"), h("span", { class: "tag" }, "autonomy: " + org.owner.mode)),
      h("div", { class: "sub" }, org.router.note)),
    panelCard(org),
    org.departments.map((d) => h("section", { class: "dept" },
      h("h2", null, d.name + " (" + d.roles.length + ")"), h("div", { class: "list" }, d.roles.map(roleCard)))));

  const TASK_COLS = [["open", "Open"], ["in_progress", "In progress"], ["blocked", "Blocked"], ["done", "Done"]];
  let taskFormEl = null;
  let boardEl = null;
  const moveTask = async (t, status, msg) => {
    try { await api("PATCH", "/tasks/" + encodeURIComponent(t.id), { status: status }); refresh(); }
    catch (e) { msg.textContent = "Failed: " + clip(e.message, 100); }
  };
  const taskCard = (t) => {
    const msg = h("span", { class: "sub" }, "");
    const i = TASK_COLS.findIndex((c) => c[0] === t.status);
    const btns = [];
    if (i > 0) btns.push(h("button", { type: "button", class: "ghost", on: { click: () => moveTask(t, TASK_COLS[i - 1][0], msg) } }, "< " + TASK_COLS[i - 1][1]));
    if (i >= 0 && i < TASK_COLS.length - 1) btns.push(h("button", { type: "button", on: { click: () => moveTask(t, TASK_COLS[i + 1][0], msg) } }, TASK_COLS[i + 1][1] + " >"));
    return h("article", { class: "item" },
      h("strong", null, clip(t.title, 120)),
      h("div", { class: "row" },
        h("span", { class: "tag " + (t.priority === "urgent" ? "bad" : (t.priority === "high" ? "warn" : "")) }, t.priority),
        h("span", { class: "tag" }, t.assigned_role || "unassigned"), h("span", { class: "sub" }, ago(t.created_at))),
      t.description ? h("div", { class: "sub" }, clip(t.description, 220)) : null,
      t.result ? h("div", { class: "sub" }, "result: " + clip(t.result, 220)) : null,
      h("div", { class: "row" }, btns, msg));
  };
  const buildTaskForm = (roleNames) => {
    const title = h("input", { type: "text", placeholder: "New task title", maxlength: 200 });
    const desc = h("textarea", { rows: 2, placeholder: "Details (optional)" });
    const prio = h("select", null, ["normal", "low", "high", "urgent"].map((p) => h("option", { value: p }, p)));
    const who = h("select", null, h("option", { value: "" }, "unassigned"), roleNames.map((r) => h("option", { value: r }, r)));
    const msg = h("span", { class: "sub" }, "");
    const go = h("button", { type: "button", class: "ok", on: { click: async () => {
      const body = { title: title.value.trim(), description: desc.value.trim(), priority: prio.value };
      if (who.value) body.assigned_role = who.value;
      if (!body.title) { msg.textContent = "Give the task a title."; return; }
      try { await api("POST", "/tasks", body); title.value = ""; desc.value = ""; msg.textContent = "Created."; refresh(); }
      catch (e) { msg.textContent = "Failed: " + clip(e.message, 100); }
    } } }, "Add task");
    return h("div", { class: "card" }, h("div", { class: "row" }, title, prio, who), desc, h("div", { class: "row" }, go, msg));
  };
  const refreshTasks = async () => {
    if (!taskFormEl) {
      const roleNames = (await api("GET", "/employees?active_only=true")).roles.map((r) => r.role);
      taskFormEl = buildTaskForm(roleNames);
      boardEl = h("div", null);
    }
    if (view.firstChild !== taskFormEl) view.replaceChildren(taskFormEl, boardEl);
    const tasks = (await api("GET", "/tasks")).tasks;
    boardEl.replaceChildren(h("div", { class: "grid" }, TASK_COLS.map((col) => {
      const items = tasks.filter((t) => t.status === col[0]);
      return h("section", null, h("h2", null, col[1] + " (" + items.length + ")"), h("div", { class: "list" }, items.map(taskCard)));
    })));
  };

  let docFormEl = null;
  let docListEl = null;
  let docMsgEl = null;
  let docInputEl = null;
  let docHelpEl = null;
  let docUrlRow = null;
  let docUrlParts = [];
  const docConfirm = new Map();
  const DOC_CONFIRM_MS = 10000;
  const uploadDocument = async (file) => {
    const body = new FormData();
    body.append("file", file);
    const res = await fetch("/upload", { method: "POST", cache: "no-store", headers: { "x-api-key": key }, body });
    if (res.status === 401) { lock("That key was not accepted."); throw new Error("unauthorized"); }
    let data = {};
    try { data = await res.json(); } catch (e) { data = {}; }
    if (!res.ok) throw new Error(clip(data.detail || ("upload failed (" + res.status + ")"), 200));
    return data;
  };
  const buildDocForm = () => {
    const input = h("input", { type: "file", accept: ".txt,.pdf,.docx" });
    docMsgEl = h("span", { class: "sub" }, "");
    const btn = h("button", { type: "button", on: { click: async () => {
      const f = input.files && input.files[0];
      if (!f) { docMsgEl.textContent = "Choose a file first."; return; }
      btn.disabled = true;
      docMsgEl.textContent = "Uploading and indexing " + clip(f.name, 60) + " (this can take a while)...";
      try {
        const r = await uploadDocument(f);
        docMsgEl.textContent = "Added " + clip(f.name, 60) + ": " + r.chunks_stored + " chunk(s).";
        input.value = "";
      } catch (e) {
        if (String(e.message) !== "unauthorized") docMsgEl.textContent = "Could not add the file: " + clip(e.message, 160);
      }
      btn.disabled = false;
      await refreshDocuments();
    } } }, "Upload");
    docInputEl = input;
    docHelpEl = h("p", { class: "sub" }, "Your AI employees answer from the documents listed here.");
    const urlInput = h("input", { type: "text", placeholder: "example.com/page", maxlength: 2048 });
    const urlBtn = h("button", { type: "button", on: { click: async () => {
      const raw = urlInput.value.trim();
      if (!raw) { docMsgEl.textContent = "Type a web address first."; return; }
      const full = /^https?:\/\//i.test(raw) ? raw : "https:" + "//" + raw;
      urlBtn.disabled = true;
      docMsgEl.textContent = "Fetching and indexing " + clip(full, 60) + " ...";
      try {
        const r = await api("POST", "/ingest/url", { url: full });
        docMsgEl.textContent = "Added " + clip(full, 60) + ": " + r.chunks_stored + " chunk(s).";
        urlInput.value = "";
      } catch (e) {
        if (String(e.message) !== "unauthorized") docMsgEl.textContent = "Could not add the page: " + clip(e.message, 160);
      }
      urlBtn.disabled = false;
      await refreshDocuments();
    } } }, "Add web page");
    docUrlParts = [urlInput, urlBtn];
    docUrlRow = h("div", { class: "row" });
    return h("section", { class: "card" }, h("h2", null, "Add a document"), docHelpEl,
      h("div", { class: "row" }, input, btn), docUrlRow, h("div", { class: "row" }, docMsgEl));
  };
  const docCard = (d) => {
    const isArmed = (id) => docConfirm.has(id) && Date.now() - docConfirm.get(id) < DOC_CONFIRM_MS;
    const del = h("button", { type: "button", class: "bad", on: { click: async () => {
      if (!isArmed(d.id)) { docConfirm.set(d.id, Date.now()); await refreshDocuments(); return; }
      docConfirm.delete(d.id);
      del.disabled = true;
      try {
        const r = await api("DELETE", "/documents/" + encodeURIComponent(d.id));
        docMsgEl.textContent = (r && r.deleted) ? "Deleted " + clip(d.filename, 60) + "." + (r.graph === "failed" ? " Warning: the knowledge graph could not be cleaned, so entity names from this document may remain." : "") : "The server did not confirm the delete.";
      } catch (e) {
        if (String(e.message) !== "unauthorized") docMsgEl.textContent = "Could not delete: " + clip(e.message, 160);
      }
      await refreshDocuments();
    } } }, isArmed(d.id) ? "Click again to delete" : "Delete");
    const folder = d.source && d.source.grant;
    return h("article", { class: "item" },
      h("div", { class: "row" }, h("strong", null, clip(d.filename, 120)), h("span", { class: "tag" }, d.chunks + " chunk(s)"),
        folder ? h("span", { class: "tag" }, "from folder " + clip(d.source.grant, 32)) : null,
        h("span", { class: "sub" }, "added " + ago(d.uploaded_at)),
        folder ? h("span", { class: "sub" }, "kept up to date by the folder") : del));
  };
  // ---- Folders granted for knowledge: read automatically; the owner approves the first read of each ----
  let docFolderEl = null;
  const mb = (b) => { const m = Number(b || 0) / 1048576; return (m >= 10 ? Math.round(m) : m.toFixed(1)) + " MB"; };
  const folderCard = (g) => {
    const name = clip(g.grant, 32);
    if (g.state === "waiting_approval") {
      const btn = h("button", { type: "button", on: { click: async () => {
        btn.disabled = true;
        try {
          await api("POST", "/folder-ingest/approve", { grant: g.grant });
          docMsgEl.textContent = "Started reading folder " + name + ". New documents appear in the list below.";
        } catch (e) {
          if (String(e.message) !== "unauthorized") docMsgEl.textContent = "Could not approve: " + clip(e.message, 160);
        }
        await refreshDocuments();
      } } }, "Approve and start");
      return h("article", { class: "item" },
        h("div", { class: "row" }, h("strong", null, name), h("span", { class: "tag" }, "waiting for you")),
        h("p", { class: "sub" }, num(g.new) + " file(s), " + mb(g.bytes_new) + ", will be read and embedded. With a hosted embedding provider this can cost money. Nothing is read until you approve."),
        h("div", { class: "row" }, btn));
    }
    const notes = { no_manifest: "waiting for the first copy", stale_manifest: "copy is out of date", error: "could not be checked" };
    const todo = Number(g.new || 0) + Number(g.changed || 0);
    const bits = [num(g.staged) + " file(s) copied", num(g.ingested) + " document(s) indexed"];
    if (todo > 0) bits.push(num(todo) + " waiting");
    if (g.failed) bits.push(num(g.failed) + " failed");
    if (g.unsupported) bits.push(num(g.unsupported) + " skipped (type not supported)");
    if (g.truncated) bits.push("large folder, copied in parts");
    return h("article", { class: "item" },
      h("div", { class: "row" }, h("strong", null, name), h("span", { class: "tag" }, notes[g.state] || (todo > 0 ? "catching up" : "up to date"))),
      notes[g.state] ? null : h("p", { class: "sub" }, bits.join(", ")));
  };
  const renderFolders = (fi) => {
    if (!fi || !fi.enabled) return [];
    const last = fi.last_run ? ago(new Date(fi.last_run * 1000).toISOString()) : "not yet";
    return [h("section", { class: "card" }, h("h2", null, "Folders"),
      h("p", { class: "sub" }, "Folders you granted for knowledge are read automatically every " + fi.interval_minutes + " min. Last check: " + last + "."),
      fi.schema_ready === false ? h("p", { class: "err" }, "The database needs db/schema.sql applied before folders can be read.") : null,
      fi.runner === "error" ? h("p", { class: "err" }, "The sandbox runner did not answer. Check that it is running with computer control on.") : null,
      fi.grants && fi.grants.length ? h("div", { class: "list" }, fi.grants.map(folderCard))
        : h("p", { class: "empty" }, "No folder copied yet. On the machine run: ragleap files add /path/to/folder --name docs --purpose knowledge"))];
  };
  const refreshDocuments = async () => {
    if (!docFormEl) { docFormEl = buildDocForm(); docListEl = h("div", null); docFolderEl = h("div", null); }
    if (view.firstChild !== docFormEl) view.replaceChildren(docFormEl, docFolderEl, docListEl);
    const info = await api("GET", "/documents");
    let fi = null;
    try { fi = await api("GET", "/folder-ingest"); } catch (e) { if (String(e.message) === "unauthorized") throw e; }
    docFolderEl.replaceChildren(...renderFolders(fi));
    const docs = info.documents;
    if (info.formats && docInputEl) {
      docInputEl.setAttribute("accept", info.formats.join(","));
      docHelpEl.textContent = "Supported: " + info.formats.join(" ") + " (up to " + (info.max_mb || 20) + " MB each). Your AI employees answer from the documents listed here.";
    }
    if (docUrlRow) docUrlRow.replaceChildren(...(info.url_ingest ? docUrlParts : []));
    docListEl.replaceChildren(docs.length ? h("div", { class: "list" }, docs.map(docCard)) : h("p", { class: "empty" }, "No documents yet. Add one above."));
  };

  // ---- Files tab: folders the owner granted to AI employees. Read-only: grants are made only on the machine ----
  const GRANT_NAME = /^[a-z0-9][a-z0-9_-]{0,31}$/;
  const grantCommand = (name) => "ragleap files add /path/to/folder --name " + name + " --mode read";
  const renderFiles = (info, log) => {
    const notes = [];
    if (!info.tools_enabled) notes.push("Agent file tools are off. To turn them on, set FILE_TOOLS_ENABLED=true in .env and restart the app.");
    if (info.runner === "not_configured") notes.push("The sandbox runner is not set up (no SANDBOX_TOKEN), so no folders can be granted.");
    else if (info.runner === "unreachable" || info.runner === "error") notes.push("The sandbox runner did not answer. Check that the sandbox service is running.");
    else if (!info.computer_control) notes.push("File access is off or paused on the machine. Turn it on with: ragleap files on (and COMPUTER_CONTROL=true).");
    const grants = info.grants || [];
    const requests = (log || []).filter((r) => r.action_type === "request_access" && r.approved && GRANT_NAME.test(String(r.target))).slice(0, 10);
    return h("div", { class: "list" },
      notes.map((n) => h("p", { class: "sub" }, n)),
      h("p", { class: "sub" }, "Folders are granted only by a command on this machine, never from this page. To stop all file access right now, run: ragleap files off"),
      grants.length ? grants.map((g) => h("article", { class: "item" },
        h("div", { class: "row" }, h("strong", null, g.name), h("span", { class: "tag" }, g.mode), h("span", { class: "tag" }, g.purpose),
          h("span", { class: "sub" }, g.expires ? "expires " + when(g.expires) : "no expiry"))))
        : h("p", { class: "empty" }, "No folders are granted. To grant one, run: " + grantCommand("NAME")),
      requests.length ? h("p", { class: "sub" }, "Approved access requests. Approving grants nothing; run the command to give access.") : null,
      requests.map((r) => h("article", { class: "item" },
        h("div", { class: "row" }, h("strong", null, r.target), r.role ? h("span", { class: "tag" }, r.role) : null, h("span", { class: "sub" }, when(r.created_at))),
        h("div", { class: "sub" }, "Reason: " + clip(r.content, 300)),
        h("pre", null, grantCommand(r.target)))));
  };

  // ---- Proactive tab: scheduled prompts that an AI employee runs on its own ----
  let proFormEl = null;
  let proListEl = null;
  let proMsgEl = null;
  const proConfirm = new Map();
  const PRO_CONFIRM_MS = 10000;
  const scheduleText = (t) => (t.cron ? "cron " + t.cron + " (" + t.timezone + ")" : "every " + t.schedule_minutes + " min");
  const buildProactiveForm = (roleNames) => {
    const name = h("input", { type: "text", placeholder: "Name, e.g. Morning sales summary", maxlength: 200 });
    const who = h("select", null, roleNames.map((r) => h("option", { value: r }, r)));
    const prompt = h("textarea", { rows: 3, placeholder: "What should the AI employee do each time? Up to 4000 characters.", maxlength: 4000 });
    const kind = h("select", { on: { change: () => {
      when_.setAttribute("placeholder", kind.value === "cron" ? "0 9 * * 1-5" : "60");
      tz.disabled = kind.value !== "cron";
    } } }, h("option", { value: "cron" }, "Cron schedule"), h("option", { value: "minutes" }, "Every N minutes"));
    const when_ = h("input", { type: "text", placeholder: "0 9 * * 1-5", maxlength: 100 });
    let zone = "UTC";
    try { zone = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC"; } catch (e) { zone = "UTC"; }
    const tz = h("input", { type: "text", placeholder: "Time zone", value: zone, maxlength: 64 });
    proMsgEl = h("span", { class: "sub" }, "");
    const go = h("button", { type: "button", class: "ok", on: { click: async () => {
      const body = { name: name.value.trim(), role: who.value, prompt: prompt.value.trim(), is_active: true };
      if (!body.name || !body.prompt) { proMsgEl.textContent = "Give the trigger a name and a prompt."; return; }
      if (kind.value === "cron") { body.cron = when_.value.trim(); body.timezone = tz.value.trim() || "UTC"; }
      else { body.schedule_minutes = parseInt(when_.value.trim(), 10); }
      go.disabled = true;
      try {
        await api("POST", "/proactive-triggers", body);
        name.value = "";
        prompt.value = "";
        proMsgEl.textContent = "Added.";
      } catch (e) {
        if (String(e.message) !== "unauthorized") proMsgEl.textContent = "Could not add: " + clip(e.message, 160);
      }
      go.disabled = false;
      await refreshProactive();
    } } }, "Add trigger");
    return h("section", { class: "card" }, h("h2", null, "Add a proactive trigger"),
      h("p", { class: "sub" }, "A trigger makes an AI employee run a prompt on a schedule. The answer reaches you through the approval gate, so look in the Approvals and Activity tabs. While autonomy mode is off, actions are skipped. Cron example: 0 9 * * 1-5 means 09:00 on weekdays in the time zone you give."),
      h("div", { class: "row" }, name, who), prompt, h("div", { class: "row" }, kind, when_, tz), h("div", { class: "row" }, go, proMsgEl));
  };
  const triggerCard = (t) => {
    const isArmed = () => proConfirm.has(t.id) && Date.now() - proConfirm.get(t.id) < PRO_CONFIRM_MS;
    const toggleBtn = h("button", { type: "button", class: "ghost", on: { click: async () => {
      toggleBtn.disabled = true;
      try {
        await api("PATCH", "/proactive-triggers/" + encodeURIComponent(t.id), { is_active: !t.is_active });
        proMsgEl.textContent = (t.is_active ? "Paused " : "Resumed ") + clip(t.name, 60) + ".";
      } catch (e) {
        if (String(e.message) !== "unauthorized") proMsgEl.textContent = "Could not change it: " + clip(e.message, 160);
      }
      await refreshProactive();
    } } }, t.is_active ? "Pause" : "Resume");
    const del = h("button", { type: "button", class: "bad", on: { click: async () => {
      if (!isArmed()) { proConfirm.set(t.id, Date.now()); await refreshProactive(); return; }
      proConfirm.delete(t.id);
      del.disabled = true;
      try {
        await api("DELETE", "/proactive-triggers/" + encodeURIComponent(t.id));
        proMsgEl.textContent = "Deleted " + clip(t.name, 60) + ".";
      } catch (e) {
        if (String(e.message) !== "unauthorized") proMsgEl.textContent = "Could not delete: " + clip(e.message, 160);
      }
      await refreshProactive();
    } } }, isArmed() ? "Click again to delete" : "Delete");
    return h("article", { class: "item" },
      h("div", { class: "row" }, h("strong", null, clip(t.name, 100)), h("span", { class: "tag" }, t.role),
        h("span", { class: "tag " + (t.is_active ? "ok" : "warn") }, t.is_active ? "active" : "paused"), toggleBtn, del),
      h("div", { class: "sub" }, scheduleText(t) + " | last run " + (t.last_run_at ? ago(t.last_run_at) : "never") + " | next run " + (t.is_active && t.next_run_at ? when(t.next_run_at) : "-")),
      h("pre", null, clip(t.prompt, 400)));
  };
  const refreshProactive = async () => {
    if (!proFormEl) {
      const roleNames = (await api("GET", "/employees?active_only=true")).roles.map((r) => r.role);
      proFormEl = buildProactiveForm(roleNames);
      proListEl = h("div", null);
    }
    if (view.firstChild !== proFormEl) view.replaceChildren(proFormEl, proListEl);
    const triggers = (await api("GET", "/proactive-triggers")).triggers;
    proListEl.replaceChildren(triggers.length
      ? h("div", { class: "list" }, triggers.map((t) => triggerCard(t)))
      : h("p", { class: "empty" }, "No proactive triggers yet. Add one above."));
  };

  // ---- Writing and Sales tabs: spell check, report templates, ad drafts and sales analysis (each is switched on by its own setting) ----
  const offText = (e, flag) => (String(e.message) === "Not enabled."
    ? "This part is off. To turn it on, set " + flag + "=true in .env and restart the app."
    : "Could not do it: " + clip(e.message, 160));
  const field = (tag, props) => h(tag, Object.assign({ maxlength: 300 }, props));
  const writingCard = (title, hint, ...kids) => h("section", { class: "card" }, h("h3", null, title), h("p", { class: "sub" }, hint), ...kids);

  const spellSection = () => {
    const text = h("textarea", { rows: 6, maxlength: 6000, placeholder: "Paste the text to check" });
    const msg = h("p", { class: "sub" }, "");
    const out = h("div", null);
    let state = null;
    const showResult = (d) => {
      const res = h("textarea", { rows: 6 });
      res.value = d.text;
      res.readOnly = true;
      out.replaceChildren(h("div", null, h("p", { class: "sub" }, "Applied " + d.applied + ", skipped " + d.skipped + ". Nothing is stored."), res));
    };
    const render = () => {
      const list = h("div", { class: "list" }, state.changes.map((c) => {
        const on = state.accept.has(c.id);
        return h("article", { class: "item" },
          h("div", { class: "row" }, h("strong", null, clip(c.find, 80) + "  ->  " + clip(c.replace, 80)),
            h("button", { type: "button", class: on ? "ok" : "ghost", on: { click: () => { if (on) state.accept.delete(c.id); else state.accept.add(c.id); render(); } } }, on ? "Accepted" : "Accept")),
          c.reason ? h("div", { class: "sub" }, clip(c.reason, 160)) : null);
      }));
      const all = h("button", { type: "button", class: "ghost", on: { click: () => { state.changes.forEach((c) => state.accept.add(c.id)); render(); } } }, "Accept all");
      const apply = h("button", { type: "button", class: "ok", on: { click: async () => {
        try { showResult(await api("POST", "/spellcheck/apply", { text: state.text, changes: state.changes, accept: Array.from(state.accept) })); } catch (e) { if (String(e.message) !== "unauthorized") msg.textContent = offText(e, "SPELLCHECK_ENABLED"); }
      } } }, "Apply accepted changes");
      out.replaceChildren(h("div", null, list, h("div", { class: "row" }, all, apply)));
    };
    const go = h("button", { type: "button", class: "ok", on: { click: async () => {
      msg.textContent = "Checking ...";
      out.replaceChildren();
      try {
        const d = await api("POST", "/spellcheck", { text: text.value });
        state = { text: text.value, changes: d.changes || [], accept: new Set() };
        msg.textContent = state.changes.length ? "Review each change, then apply the ones you accept." : "No changes proposed.";
        if (state.changes.length) render();
      } catch (e) { if (String(e.message) !== "unauthorized") msg.textContent = offText(e, "SPELLCHECK_ENABLED"); }
    } } }, "Check");
    return writingCard("Spell check", "The model only proposes changes. You accept the ones you want; nothing is changed or stored without you.", text, h("div", { class: "row" }, go, msg), out);
  };

  const templateSection = () => {
    const picker = h("div", { class: "row" });
    const form = h("div", null);
    const out = h("div", null);
    const msg = h("p", { class: "sub" }, "Loading ...");
    const choose = (t) => {
      const inputs = {};
      const rows = t.fields.map((f) => {
        inputs[f.name] = f.kind === "lines" ? h("textarea", { rows: 3, maxlength: 2000, placeholder: f.label }) : field("input", { type: "text", placeholder: f.label });
        return h("label", { class: "sub" }, f.label + (f.required ? " (required)" : ""), inputs[f.name]);
      });
      const run = h("button", { type: "button", class: "ok", on: { click: async () => {
        const values = {};
        t.fields.forEach((f) => { if (inputs[f.name].value.trim()) values[f.name] = inputs[f.name].value; });
        try {
          const d = await api("POST", "/report-templates/" + encodeURIComponent(t.id) + "/render", { values });
          const pre = h("pre", null, clip(JSON.stringify(d.spec, null, 2), 4000));
          out.replaceChildren(h("div", null, h("p", { class: "sub" }, "The outline for a " + d.kind + " file. No file was made. An AI employee can build the file from it when the office file tool is on."), pre));
        } catch (e) { if (String(e.message) !== "unauthorized") out.replaceChildren(h("p", { class: "sub" }, clip(e.message, 200))); }
      } } }, "Fill the template");
      form.replaceChildren(h("div", { class: "list" }, h("strong", null, t.title), ...rows, run));
      out.replaceChildren();
    };
    api("GET", "/report-templates").then((d) => {
      msg.textContent = "Pick a template, fill the fields and get the outline.";
      picker.replaceChildren(h("div", { class: "row" }, (d.templates || []).map((t) => h("button", { type: "button", class: "ghost", on: { click: () => choose(t) } }, t.title))));
    }).catch((e) => { if (String(e.message) !== "unauthorized") msg.textContent = offText(e, "REPORT_TEMPLATES_ENABLED"); });
    return writingCard("Report templates", "Ready-made outlines for Word, Excel and PowerPoint files.", msg, picker, form, out);
  };

  const AD_PLATFORMS = [["x", "X"], ["linkedin", "LinkedIn"], ["instagram", "Instagram"], ["facebook", "Facebook"], ["google_search", "Google search ad"]];
  const AD_TONES = ["friendly", "professional", "playful", "urgent", "calm"];
  const adSection = () => {
    const st = { platform: "linkedin", tone: "friendly" };
    const pick = (key, ids, label) => {
      const row = h("div", { class: "row" });
      const paint = () => row.replaceChildren(h("div", { class: "row" }, ids.map((id) => h("button", { type: "button", class: st[key] === id ? "tab on" : "tab", on: { click: () => { st[key] = id; paint(); } } }, label(id)))));
      paint();
      return row;
    };
    const offer = field("input", { type: "text", placeholder: "What you offer (required)" });
    const audience = field("input", { type: "text", placeholder: "Who it is for" });
    const goal = field("input", { type: "text", placeholder: "Goal, for example: book a demo" });
    const language = field("input", { type: "text", maxlength: 40, placeholder: "Language (default English)" });
    const facts = h("textarea", { rows: 4, maxlength: 2000, placeholder: "Facts the draft may use, one per line (up to 10). Prices, dates and numbers must be here." });
    const variants = field("input", { type: "text", maxlength: 1, placeholder: "How many drafts, 1 to 3" });
    const msg = h("p", { class: "sub" }, "");
    const out = h("div", null);
    const go = h("button", { type: "button", class: "ok", on: { click: async () => {
      const n = Number(variants.value || 2);
      const brief = { platform: st.platform, offer: offer.value, audience: audience.value, goal: goal.value, tone: st.tone,
        facts: facts.value.split("\n").map((x) => x.trim()).filter(Boolean), variants: Number.isInteger(n) ? n : 2 };
      if (language.value.trim()) brief.language = language.value.trim();
      msg.textContent = "Writing ...";
      out.replaceChildren();
      try {
        const d = await api("POST", "/ad-drafts", { brief });
        msg.textContent = "Nothing was posted, stored or sent. Read every draft and fix what is flagged.";
        out.replaceChildren(h("div", { class: "list" }, (d.drafts || []).map((x) => h("article", { class: "item" },
          h("pre", null, clip(x.text, 3000)),
          h("div", { class: "row" }, h("span", { class: "sub" }, x.length + " of " + d.limit + " characters"),
            (x.flags || []).length ? (x.flags || []).map((f) => h("span", { class: "tag warn" }, clip(f, 100))) : h("span", { class: "tag" }, "no flags"))))),
          (d.notes || []).length ? h("p", { class: "sub" }, (d.notes || []).map((n) => clip(n, 160)).join(" ")) : null);
      } catch (e) { if (String(e.message) !== "unauthorized") msg.textContent = offText(e, "AD_DRAFTS_ENABLED"); }
    } } }, "Write drafts");
    return writingCard("Ad and social drafts", "Drafts for you to read. Code checks length, hashtags, numbers that are not in your facts and claim words that need proof. Nothing is posted.",
      pick("platform", AD_PLATFORMS.map((p) => p[0]), (id) => AD_PLATFORMS.find((p) => p[0] === id)[1]), offer, audience, goal, pick("tone", AD_TONES, (t) => t), language, facts, variants, h("div", { class: "row" }, go, msg), out);
  };

  const AD_DAYS = [["mon", "Mon"], ["tue", "Tue"], ["wed", "Wed"], ["thu", "Thu"], ["fri", "Fri"], ["sat", "Sat"], ["sun", "Sun"]];
  const adCalendarSection = () => {
    const days = new Set(["mon", "wed", "fri"]);
    const dayRow = h("div", { class: "row" });
    const paintDays = () => dayRow.replaceChildren(h("div", { class: "row" }, AD_DAYS.map((d) => h("button", { type: "button", class: days.has(d[0]) ? "tab on" : "tab",
      on: { click: () => { if (days.has(d[0])) days.delete(d[0]); else days.add(d[0]); paintDays(); } } }, d[1]))));
    paintDays();
    const items = h("textarea", { rows: 5, maxlength: 4000, placeholder: "One post per line: the platform, a colon, then a short label. For example:\nlinkedin: Launch announcement\nx: Tip of the week\nPlatforms: x, linkedin, instagram, facebook, google_search. Up to 60 lines." });
    const start = field("input", { type: "text", maxlength: 10, placeholder: "First day, for example 2026-12-14" });
    const time = field("input", { type: "text", maxlength: 5, placeholder: "Time of day, for example 10:00 (default 10:00)" });
    const msg = h("p", { class: "sub" }, "");
    const out = h("div", null);
    const go = h("button", { type: "button", class: "ok", on: { click: async () => {
      const list = items.value.split("\n").map((x) => x.trim()).filter(Boolean).map((line) => {
        const i = line.indexOf(":");
        return { platform: (i < 0 ? "" : line.slice(0, i)).trim().toLowerCase(), label: (i < 0 ? line : line.slice(i + 1)).trim() };
      });
      const body = { items: list, start_date: start.value.trim(), weekdays: AD_DAYS.map((d) => d[0]).filter((d) => days.has(d)), time: time.value.trim() || "10:00" };
      msg.textContent = "Planning ...";
      out.replaceChildren();
      try {
        const d = await api("POST", "/ad-drafts/calendar", body);
        const rest = d.unscheduled || [];
        msg.textContent = "Nothing is posted. This only lays out the days; you post by hand.";
        out.replaceChildren(h("div", { class: "list" }, (d.entries || []).map((e) => h("article", { class: "item" },
          h("div", { class: "row" }, h("strong", null, e.date + " " + e.weekday + " " + e.time), h("span", { class: "tag" }, clip(e.platform, 20)), h("span", null, clip(e.label, 80))))),
          rest.length ? h("p", { class: "sub" }, "Not scheduled in the next 120 days (" + rest.length + "): " + rest.map((x) => clip(x.label, 40)).join(", ")) : null,
          (d.notes || []).length ? h("p", { class: "sub" }, (d.notes || []).map((n) => clip(n, 160)).join(" ")) : null));
      } catch (e) { if (String(e.message) !== "unauthorized") msg.textContent = offText(e, "AD_DRAFTS_ENABLED"); }
    } } }, "Make the calendar");
    return writingCard("Content calendar", "Put the drafts you chose on the days you post, one per day. No model is used and nothing is posted.",
      items, start, h("div", { class: "sub" }, "Days to post:"), dayRow, time, h("div", { class: "row" }, go, msg), out);
  };

  let writingWrap = null;
  const refreshWriting = async () => {
    if (!writingWrap) writingWrap = h("div", { class: "list" }, spellSection(), templateSection(), adSection(), adCalendarSection());
    if (view.firstChild !== writingWrap) view.replaceChildren(writingWrap);
  };

  const salesState = { source: "", period: "month", mask: true };
  let salesWrap = null;
  let salesSrcBox = null;
  const salesBars = (chart) => {
    const vals = (chart && chart.values) || [];
    const top = Math.max(1, ...vals.map((v) => Math.abs(v)));
    return h("pre", null, (chart.labels || []).map((l, i) => l + "  " + "#".repeat(Math.round(Math.abs(vals[i]) / top * 30)) + "  " + vals[i]).join("\n"));
  };
  const salesList = (title, rows, unit) => h("div", null, h("strong", null, title), h("div", { class: "list" }, rows.map((r) =>
    h("div", { class: "sub" }, clip(r.name, 60) + "  " + r.total + "  (" + r.orders + " orders" + (r.share_percent != null ? ", " + r.share_percent + "%" : "") + ", rows " + (r.rows || []).slice(0, 5).join(", ") + ")"))));
  const salesShow = (box, r) => {
    box.replaceChildren(h("div", { class: "list" },
      h("div", { class: "row" }, h("strong", null, "Total " + r.total + (r.currency ? " " + r.currency : "")), h("span", { class: "sub" }, r.orders + " orders, average " + r.average + ", refunds " + r.refunds.count + " (" + r.refunds.total + ")")),
      h("div", { class: "sub" }, "Rows: " + r.rows_total + " read, " + r.rows_used + " used, " + r.rows_skipped + " skipped. Columns used: " + Object.keys(r.columns).map((k) => k + "=" + r.columns[k]).join(", ")),
      r.growth ? h("div", { class: "sub" }, "Latest " + r.growth.latest + " against " + r.growth.previous + ": " + r.growth.change + (r.growth.percent != null ? " (" + r.growth.percent + "%)" : "")) : null,
      salesBars(r.chart),
      (r.top_products || []).length ? salesList("Top products", r.top_products) : null,
      (r.top_customers || []).length ? salesList("Top customers", r.top_customers) : null,
      (r.notes || []).length ? h("p", { class: "sub" }, r.notes.map((n) => clip(n, 200)).join(" ")) : null));
  };
  const buildSales = () => {
    const mapping = {};
    const colInputs = ["date", "amount", "product", "customer"].map((k) => { const i = field("input", { type: "text", maxlength: 60, placeholder: "Column for " + k + " (optional)" }); mapping[k] = i; return i; });
    const currency = field("input", { type: "text", maxlength: 8, placeholder: "Currency, for example USD (optional)" });
    const msg = h("p", { class: "sub" }, "Pick a data source.");
    const out = h("div", null);
    salesSrcBox = h("div", null);
    const pbtn = {};
    const paintPeriods = () => Object.keys(pbtn).forEach((k) => pbtn[k].classList.toggle("on", k === salesState.period));
    ["day", "week", "month", "quarter", "year"].forEach((p) => { pbtn[p] = h("button", { type: "button", class: "tab", on: { click: () => { salesState.period = p; paintPeriods(); } } }, p); });
    const periods = h("div", { class: "row" }, Object.keys(pbtn).map((k) => pbtn[k]));
    paintPeriods();
    const maskBtn = h("button", { type: "button", class: "ghost", on: { click: () => { salesState.mask = !salesState.mask; maskBtn.textContent = salesState.mask ? "Customers are masked" : "Customers are shown"; } } }, "Customers are masked");
    const go = h("button", { type: "button", class: "ok", on: { click: async () => {
      if (!salesState.source) { msg.textContent = "Pick a data source first."; return; }
      const map = {};
      Object.keys(mapping).forEach((k) => { if (mapping[k].value.trim()) map[k] = mapping[k].value.trim(); });
      msg.textContent = "Working ...";
      out.replaceChildren();
      try {
        const r = await api("POST", "/integrations/" + encodeURIComponent(salesState.source) + "/sales-analysis", { mapping: map, period: salesState.period, currency: currency.value.trim(), mask_customers: salesState.mask });
        msg.textContent = "Numbers are worked out by code from the source rows. Nothing is changed.";
        salesShow(out, r);
      } catch (e) { if (String(e.message) !== "unauthorized") msg.textContent = offText(e, "SALES_ANALYSIS_ENABLED"); }
    } } }, "Analyse");
    return h("div", { class: "list" }, writingCard("Sales analysis", "Totals, periods, growth, top products and customers from a connected data source. Read only.",
      salesSrcBox, periods, h("div", { class: "row" }, colInputs), currency, h("div", { class: "row" }, maskBtn, go), msg, out));
  };
  const refreshSales = async () => {
    if (!salesWrap) salesWrap = buildSales();
    if (view.firstChild !== salesWrap) view.replaceChildren(salesWrap);
    try {
      const sources = (await api("GET", "/integrations")).data_sources || [];
      salesSrcBox.replaceChildren(sources.length
        ? h("div", { class: "row" }, sources.map((s) => h("button", { type: "button", class: salesState.source === s.id ? "tab on" : "tab", on: { click: () => { salesState.source = s.id; refreshSales(); } } }, clip(s.name || s.id, 40))))
        : h("p", { class: "empty" }, "No data sources yet. Add one on the Connectors tab."));
    } catch (e) { if (String(e.message) !== "unauthorized") salesSrcBox.replaceChildren(h("p", { class: "empty" }, "Could not load the data sources.")); }
  };

  // ---- Skills and Memory tabs: what the AI employees learned. Same table; Skills shows the learned sources only ----
  const SKILL_SOURCES = "interaction,auto_learn,owner_approval,owner,import";
  const memState = { skills: { q: "", mode: "all", offset: 0 }, memory: { q: "", mode: "all", offset: 0 } };
  const memEls = {};
  const memSel = new Set();
  const MEM_PAGE = 25;
  const memNote = (kind, text) => { if (memEls[kind]) memEls[kind].msg.textContent = text; };
  const memOwner = () => !!me && RANK[me.role] >= RANK.owner;
  // Two clicks: the first one only arms the button (and pauses the page refresh), the second one acts.
  const memConfirm = (label, kind, action) => {
    const b = h("button", { type: "button", class: kind }, label);
    let timeout = null;
    b.addEventListener("click", async () => {
      if (!b.dataset.armed) {
        b.dataset.armed = "1";
        armed = true;
        b.textContent = "Click again to confirm";
        timeout = setTimeout(() => { delete b.dataset.armed; b.textContent = label; armed = false; }, 6000);
        return;
      }
      clearTimeout(timeout);
      armed = false;
      b.disabled = true;
      await action();
    });
    return b;
  };
  const memCall = async (kind, method, path, body, done) => {
    try {
      await api(method, path, body);
      memNote(kind, done);
    } catch (e) {
      if (String(e.message) !== "unauthorized") memNote(kind, "Could not do it: " + clip(e.message, 160));
    }
    armed = false;
    await refreshMem(kind);
  };
  const memEditPanel = (kind, it, holder) => {
    const text = h("textarea", { rows: 6, maxlength: 4000 });
    const tags = h("input", { type: "text", maxlength: 600, placeholder: "Tags, separated by commas" });
    const imp = h("input", { type: "text", maxlength: 5, placeholder: "Importance 0 to 1" });
    const days = h("input", { type: "text", maxlength: 5, placeholder: "Review after days" });
    const why = h("input", { type: "text", maxlength: 200, placeholder: "Why (saved with the old version)" });
    const msg = h("span", { class: "sub" }, "Loading ...");
    const save = h("button", { type: "button", class: "ok", disabled: true }, "Save");
    const close = h("button", { type: "button", class: "ghost", on: { click: () => { armed = false; holder.replaceChildren(); } } }, "Cancel");
    api("GET", "/memory/" + encodeURIComponent(it.id)).then((d) => {
      text.value = d.item.text;
      tags.value = (d.item.tags || []).filter((t) => !String(t).startsWith("source:")).join(", ");
      imp.value = String(d.item.importance);
      days.value = String(d.item.review_after_days);
      msg.textContent = "Changing the text, tags or importance saves the old version first.";
      save.disabled = false;
    }).catch((e) => { if (String(e.message) !== "unauthorized") msg.textContent = "Could not load it: " + clip(e.message, 160); });
    save.addEventListener("click", async () => {
      const changes = { text: text.value, tags: tags.value.split(",").map((t) => t.trim()).filter(Boolean) };
      const i = Number(imp.value);
      const dd = Number(days.value);
      if (imp.value.trim() === "" || !isFinite(i) || days.value.trim() === "" || !Number.isInteger(dd)) { msg.textContent = "Importance must be a number and review days a whole number."; return; }
      changes.importance = i;
      changes.review_after_days = dd;
      save.disabled = true;
      await memCall(kind, "PATCH", "/memory/" + encodeURIComponent(it.id), { changes, reason: why.value.trim() }, "Saved.");
    });
    armed = true;
    return h("div", { class: "card" }, text, h("div", { class: "row" }, tags, imp, days), why, h("div", { class: "row" }, save, close, msg));
  };
  const memHistory = (kind, it, holder) => {
    const box = h("div", { class: "card" }, h("p", { class: "sub" }, "Loading ..."));
    holder.replaceChildren(box);
    armed = true;
    api("GET", "/memory/" + encodeURIComponent(it.id) + "/versions").then((d) => {
      const vs = d.versions || [];
      box.replaceChildren(vs.length ? h("div", { class: "list" }, vs.map((v) => h("article", { class: "item" },
        h("div", { class: "row" }, h("strong", null, "Version " + v.version), h("span", { class: "sub" }, when(v.created_at) + (v.reason ? " | " + clip(v.reason, 80) : "")),
          h("button", { type: "button", class: "ghost", on: { click: () => memCall(kind, "POST", "/memory/" + encodeURIComponent(it.id) + "/restore", { version: v.version }, "Restored version " + v.version + ".") } }, "Restore")),
        h("pre", null, clip(v.text, 600))))) : h("p", { class: "empty" }, "No older versions."),
      h("button", { type: "button", class: "ghost", on: { click: () => { armed = false; holder.replaceChildren(); } } }, "Close"));
    }).catch((e) => { if (String(e.message) !== "unauthorized") box.replaceChildren(h("p", { class: "sub" }, "Could not load it: " + clip(e.message, 160))); });
  };
  const memCard = (kind, it) => {
    const holder = h("div", null);
    const path = "/memory/" + encodeURIComponent(it.id);
    const tags = (it.tags || []).filter((t) => !String(t).startsWith("source:")).slice(0, 8);
    const row = h("div", { class: "row" }, h("strong", null, clip(it.summary, 160)), h("span", { class: "tag" }, it.source),
      it.disabled ? h("span", { class: "tag warn" }, "disabled") : null, it.permanent ? h("span", { class: "tag" }, "permanent") : null,
      it.review_due ? h("span", { class: "tag warn" }, "review due") : null);
    const acts = h("div", { class: "row" },
      h("button", { type: "button", class: "ghost", on: { click: () => holder.replaceChildren(memEditPanel(kind, it, holder)) } }, "Edit"),
      h("button", { type: "button", class: "ghost", on: { click: () => memCall(kind, "PATCH", path, { changes: { disabled: !it.disabled } }, it.disabled ? "Switched on." : "Switched off.") } }, it.disabled ? "Switch on" : "Switch off"),
      h("button", { type: "button", class: "ghost", on: { click: () => memHistory(kind, it, holder) } }, "History"),
      it.review_due ? h("button", { type: "button", class: "ghost", on: { click: () => memCall(kind, "POST", path + "/review", undefined, "Marked as reviewed.") } }, "Mark reviewed") : null,
      memOwner() && it.review_due && !it.permanent ? h("button", { type: "button", class: "ghost", on: { click: () => { if (memSel.has(it.id)) memSel.delete(it.id); else memSel.add(it.id); refreshMem(kind); } } }, memSel.has(it.id) ? "Unselect" : "Select for prune") : null,
      memOwner() ? memConfirm("Forget", "bad", () => memCall(kind, "DELETE", path, undefined, "Forgotten for good.")) : null);
    return h("article", { class: "item" }, row,
      it.source === "import" && it.disabled ? h("div", { class: "sub" }, "Imported and switched off. Read it, then switch it on if you trust it.") : null,
      h("div", { class: "sub" }, "importance " + it.importance + " | review every " + it.review_after_days + " d | last review " + (it.reviewed_at ? ago(it.reviewed_at) : "never") + " | added " + ago(it.created_at) + (tags.length ? " | " + tags.join(", ") : "")),
      acts, holder);
  };
  const memExport = async (kind) => {
    try {
      const d = await api("GET", "/memory/export");
      const a = document.createElement("a");
      a.href = URL.createObjectURL(new Blob([JSON.stringify(d, null, 2)], { type: "application/json" }));
      a.download = "ragleap-memory-export.json";
      a.click();
      memNote(kind, "Exported " + d.count + " entries. sha256 " + String(d.sha256).slice(0, 16) + " ...");
    } catch (e) { if (String(e.message) !== "unauthorized") memNote(kind, "Could not export: " + clip(e.message, 160)); }
  };
  // Import: the file is sent as it is; the server checks the format and the sha256. Everything arrives switched off.
  const memImport = (kind) => {
    const input = h("input", { type: "file", accept: ".json" });
    input.addEventListener("change", async () => {
      const f = input.files && input.files[0];
      if (!f) return;
      try {
        if (f.size > 1000000) throw new Error("That file is too big to import.");
        let bundle = null;
        try { bundle = JSON.parse(await f.text()); } catch (e) { throw new Error("The file is not valid JSON."); }
        const r = await api("POST", "/memory/import", { bundle });
        memNote(kind, "Imported " + r.imported + ", skipped " + r.skipped + ". Every imported entry is switched off. Read it, then switch it on if you trust it.");
        memState[kind].mode = "disabled";
        memState[kind].offset = 0;
      } catch (e) { if (String(e.message) !== "unauthorized") memNote(kind, "Could not import: " + clip(e.message, 160)); }
      input.value = "";
      await refreshMem(kind);
    });
    return h("label", { class: "sub" }, "Import a file ", input);
  };
  const buildMemShell = (kind) => {
    const st = memState[kind];
    const q = h("input", { type: "text", maxlength: 200, placeholder: "Search the text", value: st.q });
    const go = () => { st.q = q.value; st.offset = 0; refreshMem(kind); };
    q.addEventListener("keydown", (ev) => { if (ev.key === "Enter") go(); });
    const modes = {};
    const mode = (id, label) => { modes[id] = h("button", { type: "button", class: "tab", on: { click: () => { st.mode = id; st.offset = 0; refreshMem(kind); } } }, label); return modes[id]; };
    const els = { msg: h("span", { class: "sub" }, ""), list: h("div", null), bar: h("div", { class: "row" }), head: h("div", null), modes };
    els.head.appendChild(h("section", { class: "card" },
      h("p", { class: "sub" }, kind === "skills"
        ? "Skills the AI employees learned from work, and the ones you added. Switch one off to stop it being used without deleting it. Skills and memory are the same store."
        : "Everything the AI employees remember. Edit keeps the old version. Forget deletes an entry and its history for good (owner only). Nothing is deleted by itself."),
      h("div", { class: "row" }, q, h("button", { type: "button", class: "ghost", on: { click: go } }, "Search")),
      h("div", { class: "row" }, mode("all", "All"), mode("due", "Due for review"), mode("disabled", "Switched off"),
        memOwner() ? h("button", { type: "button", class: "ghost", on: { click: () => memExport(kind) } }, "Export") : null,
        memOwner() ? memImport(kind) : null), els.msg));
    els.wrap = h("div", { class: "list" }, els.head, els.bar, els.list);
    memEls[kind] = els;
    return els;
  };
  const refreshMem = async (kind) => {
    const st = memState[kind];
    let els = memEls[kind];
    if (!els) els = buildMemShell(kind);
    if (view.firstChild !== els.wrap) view.replaceChildren(els.wrap);
    Object.keys(els.modes).forEach((id) => els.modes[id].classList.toggle("on", id === st.mode));
    const base = st.mode === "due" ? "/memory/review-due?" : "/memory?";
    const qs = "limit=" + MEM_PAGE + "&offset=" + st.offset + (st.mode === "due" ? "" : "&q=" + encodeURIComponent(st.q) + (st.mode === "disabled" ? "&disabled=true" : "") + (kind === "skills" ? "&source=" + encodeURIComponent(SKILL_SOURCES) : ""));
    let d;
    try { d = await api("GET", base + qs); } catch (e) {
      if (String(e.message) === "unauthorized") return;
      els.list.replaceChildren(h("p", { class: "empty" }, String(e.message) === "Not enabled."
        ? "This screen is off. To turn it on, set MEMORY_ADMIN_ENABLED=true in .env and restart the app."
        : "Could not load the list: " + clip(e.message, 160)));
      els.bar.replaceChildren();
      return;
    }
    let items = d.items || [];
    if (st.mode === "due" && kind === "skills") items = items.filter((i) => SKILL_SOURCES.split(",").includes(i.source));
    els.list.replaceChildren(items.length ? h("div", { class: "list" }, items.map((i) => memCard(kind, i))) : h("p", { class: "empty" }, "Nothing here."));
    const total = d.total || 0;
    const prune = memOwner() && memSel.size ? memConfirm("Delete " + memSel.size + " selected (due, not permanent)", "bad", async () => {
      const ids = Array.from(memSel);
      memSel.clear();
      await memCall(kind, "POST", "/memory/prune", { ids }, "Pruned the selected entries that were due and not permanent.");
    }) : null;
    els.bar.replaceChildren();
    add(els.bar, [
      h("span", { class: "sub" }, total ? "Showing " + (st.offset + 1) + " to " + (st.offset + items.length) + " of " + total : ""),
      st.offset > 0 ? h("button", { type: "button", class: "ghost", on: { click: () => { st.offset = Math.max(0, st.offset - MEM_PAGE); refreshMem(kind); } } }, "Previous") : null,
      st.offset + MEM_PAGE < total ? h("button", { type: "button", class: "ghost", on: { click: () => { st.offset += MEM_PAGE; refreshMem(kind); } } }, "Next") : null, prune]);
  };

  // ---- Connectors tab: data sources that bring business data in as context ----
  let srcFormEl = null;
  let srcListEl = null;
  let srcMsgEl = null;
  const postForm = async (path, body) => {
    const res = await fetch(path, { method: "POST", cache: "no-store", headers: { "x-api-key": key }, body });
    if (res.status === 401) { lock("That key was not accepted."); throw new Error("unauthorized"); }
    let data = {};
    try { data = await res.json(); } catch (e) { data = {}; }
    if (!res.ok) throw new Error(clip(data.detail || ("request failed (" + res.status + ")"), 200));
    return data;
  };
  const buildSourceForm = () => {
    const name = h("input", { type: "text", placeholder: "Name, e.g. Customers", maxlength: 200 });
    const file = h("input", { type: "file", accept: ".csv" });
    const idField = h("input", { type: "text", placeholder: "Column that identifies each row", value: "user_id", maxlength: 100 });
    srcMsgEl = h("span", { class: "sub" }, "");
    const go = h("button", { type: "button", class: "ok", on: { click: async () => {
      const f = file.files && file.files[0];
      const nm = name.value.trim();
      if (!nm || !f) { srcMsgEl.textContent = "Give the source a name and choose a .csv file."; return; }
      const body = new FormData();
      body.append("name", nm);
      body.append("user_identifier_field", idField.value.trim() || "user_id");
      body.append("file", f);
      go.disabled = true;
      try {
        await postForm("/integrations/csv", body);
        srcMsgEl.textContent = "Added " + clip(nm, 60) + ". Use Sync now if it shows no records.";
        name.value = "";
        file.value = "";
      } catch (e) {
        if (String(e.message) !== "unauthorized") srcMsgEl.textContent = "Could not add the file: " + clip(e.message, 160);
      }
      go.disabled = false;
      await refreshSources();
    } } }, "Add CSV source");
    return h("section", { class: "card" }, h("h2", null, "Add a data source"),
      h("p", { class: "sub" }, "Connectors bring your business data in as context for the AI employees. Here you can add a CSV file (up to 10 MB, UTF-8), test a source and sync it. Database and API sources that need credentials are added through the API for now, because the dashboard does not store secrets for them yet."),
      h("div", { class: "row" }, name, idField), h("div", { class: "row" }, file, go), h("div", { class: "row" }, srcMsgEl));
  };
  const sourceCard = (s) => {
    const run = async (btn, path, label, okText) => {
      btn.disabled = true;
      srcMsgEl.textContent = label + " " + clip(s.name, 60) + " ...";
      try {
        const r = await api("POST", "/integrations/" + encodeURIComponent(s.id) + path);
        srcMsgEl.textContent = r.success ? okText(r) : (clip(s.name, 60) + ": failed. " + clip(r.error || r.message || "", 160));
      } catch (e) {
        if (String(e.message) !== "unauthorized") srcMsgEl.textContent = clip(s.name, 60) + ": failed. " + clip(e.message, 160);
      }
      btn.disabled = false;
      await refreshSources();
    };
    const testBtn = h("button", { type: "button", class: "ghost", on: { click: () => run(testBtn, "/test", "Testing", (r) => clip(s.name, 60) + ": connection OK. " + clip(r.message || "", 120)) } }, "Test");
    const syncBtn = h("button", { type: "button", on: { click: () => run(syncBtn, "/sync", "Syncing", (r) => clip(s.name, 60) + ": synced " + r.records_synced + " record(s).") } }, "Sync now");
    return h("article", { class: "item" },
      h("div", { class: "row" }, h("strong", null, clip(s.name, 100)), h("span", { class: "tag" }, s.source_type),
        s.last_sync_status ? h("span", { class: "tag " + (s.last_sync_status === "success" ? "ok" : "bad") }, s.last_sync_status) : h("span", { class: "tag warn" }, "never synced"),
        testBtn, syncBtn),
      h("div", { class: "sub" }, "last sync " + (s.last_sync_at ? ago(s.last_sync_at) : "never")
        + (s.last_sync_record_count !== null && s.last_sync_record_count !== undefined ? " | " + s.last_sync_record_count + " record(s)" : "")
        + (s.sync_interval_minutes ? " | auto every " + s.sync_interval_minutes + " min" : "")
        + (s.is_active === false ? " | inactive" : "")));
  };
  const refreshSources = async () => {
    if (!srcFormEl) { srcFormEl = buildSourceForm(); srcListEl = h("div", null); }
    if (view.firstChild !== srcFormEl) view.replaceChildren(srcFormEl, srcListEl);
    const sources = (await api("GET", "/integrations")).data_sources;
    srcListEl.replaceChildren(sources.length
      ? h("div", { class: "list" }, sources.map((s) => sourceCard(s)))
      : h("p", { class: "empty" }, "No data sources yet. Add a CSV file above."));
  };

  const SETTINGS_NOTE = "A value saved here wins over the .env file. Saved keys are encrypted and can never be read back.";
  const sourceTag = (it) => h("span", { class: "tag" }, it.source === "dashboard" ? "set here" : (it.source === "env" ? "from .env" : "default"));
  const llmFields = (p) => {
    const up = p.toUpperCase();
    if (p === "gemini") return [["GEMINI_CHAT_MODEL", "Model", "chat model name"], ["GEMINI_API_KEY", "API key", ""]];
    if (p === "anthropic") return [["ANTHROPIC_MODEL", "Model", "chat model name"], ["ANTHROPIC_API_KEY", "API key", ""]];
    const rows = [[up + "_MODEL", "Model", "chat model name"]];
    if (p !== "ollama") rows.push([up + "_API_KEY", "API key", ""]);
    rows.push([up + "_BASE_URL", p === "ollama" ? "Address" : "Address (optional)", "include the http prefix, e.g. host.docker.internal:11434/v1"]);
    return rows;
  };
  const embFields = (p) => {
    if (p === "gemini") return [["GEMINI_EMBEDDING_MODEL", "Model", "embedding model name"], ["GEMINI_API_KEY", "API key", ""]];
    const up = p.toUpperCase();
    const rows = [[up + "_EMBEDDING_MODEL", "Model", p === "ollama" ? "nomic-embed-text" : "embedding model name"]];
    if (p !== "ollama") rows.push([up + "_API_KEY", "API key", ""]);
    rows.push([up + "_BASE_URL", p === "ollama" ? "Address" : "Address (optional)", "include the http prefix, e.g. host.docker.internal:11434/v1"]);
    return rows;
  };
  let settingsEl = null;
  const buildSettings = (data, note) => {
    const items = {};
    data.settings.forEach((s) => { items[s.name] = s; });
    const stores = { llm: {}, emb: {}, common: {} };
    const msg = h("p", { class: "sub" }, note || "");
    const reload = async (text) => {
      try { const d = await api("GET", "/settings"); settingsEl = buildSettings(d, text); view.replaceChildren(settingsEl); }
      catch (e) { if (String(e.message) !== "unauthorized") msg.textContent = "Failed: " + clip(e.message, 120); }
    };
    const save = async (values, okText) => {
      if (!Object.keys(values).length) { msg.textContent = "Nothing to save."; return; }
      msg.textContent = "Saving...";
      try {
        const r = await api("PUT", "/settings", { values: values });
        let text = okText || "Saved.";
        const bad = (r.vector_status || []).filter((v) => v.status === "mismatch");
        if (bad.length) text += " Warning: stored documents use a different vector size, so nothing was resized. Re-ingest after clearing them, or switch back.";
        reload(text);
      } catch (e) { msg.textContent = "Failed: " + clip(e.message, 160); }
    };
    const field = (store, name, label, hint) => {
      const it = items[name];
      if (!it) return null;
      const el = h("input", { type: it.secret ? "password" : "text", placeholder: it.secret && it.is_set ? "leave blank to keep" : (hint || ""), autocomplete: "off", maxlength: 512 });
      if (!it.secret) el.value = it.value || "";
      store[name] = { el: el, secret: it.secret, orig: it.secret ? "" : (it.value || "") };
      let tag;
      if (it.secret) tag = h("span", { class: "tag " + (it.is_set ? "ok" : "") }, it.is_set ? (it.source === "dashboard" ? "saved, hidden" : "set in .env, hidden") : "not set");
      else tag = sourceTag(it);
      const rm = it.secret && it.source === "dashboard"
        ? h("button", { type: "button", class: "ghost", on: { click: () => save({ [name]: null }, "Removed.") } }, "Remove") : null;
      return h("div", { class: "row" }, h("label", { class: "sub" }, label), el, tag, rm);
    };
    const select = (list, current) => {
      const s = h("select", null, list.map((p) => h("option", { value: p }, p)));
      if (list.includes(current)) s.value = current;
      return s;
    };
    const origLlm = ((items.LLM_PROVIDER && items.LLM_PROVIDER.value) || "gemini").toLowerCase();
    const origEmb = ((items.EMBEDDING_PROVIDER && items.EMBEDDING_PROVIDER.value) || "gemini").toLowerCase();
    const llmSel = select(data.providers.llm, origLlm);
    const embSel = select(data.providers.embedding, origEmb);
    const llmBox = h("div", { class: "list" });
    const embBox = h("div", { class: "list" });
    const draw = (box, store, rows) => {
      Object.keys(store).forEach((k) => { delete store[k]; });
      box.replaceChildren(...rows.map((r) => field(store, r[0], r[1], r[2])).filter(Boolean));
    };
    const drawLlm = () => draw(llmBox, stores.llm, llmFields(llmSel.value));
    const drawEmb = () => draw(embBox, stores.emb, embFields(embSel.value));
    llmSel.addEventListener("change", drawLlm);
    embSel.addEventListener("change", drawEmb);
    drawLlm();
    drawEmb();
    const fallbackRow = field(stores.common, "LLM_FALLBACK_PROVIDERS", "Fallbacks", "comma separated, e.g. groq,gemini");
    const dimsRow = field(stores.common, "EMBEDDING_DIMENSIONS", "Vector size", "must match the model, e.g. 768 or 3072");
    const collect = () => {
      const out = {};
      Object.values(stores).forEach((store) => Object.keys(store).forEach((n) => {
        const f = store[n];
        const v = f.el.value.trim();
        if (f.secret) { if (v) out[n] = v; } else if (v !== f.orig) out[n] = v;
      }));
      if (llmSel.value !== origLlm) out.LLM_PROVIDER = llmSel.value;
      if (embSel.value !== origEmb) out.EMBEDDING_PROVIDER = embSel.value;
      return out;
    };
    const testBtn = (label, path) => h("button", { type: "button", on: { click: async () => {
      msg.textContent = "Testing the saved settings (save first if you changed something)...";
      try {
        const r = await api("POST", path);
        msg.textContent = r.ok ? ("Works: " + r.provider + " / " + r.model + (r.dimensions ? " (" + r.dimensions + " dims)" : "")) : ("Problem: " + (r.hint || r.error));
      } catch (e) { msg.textContent = "Failed: " + clip(e.message, 120); }
    } } }, label);
    return h("div", { class: "list" },
      h("p", { class: "sub" }, SETTINGS_NOTE),
      data.encryption_ready ? null : h("p", { class: "err" }, "Keys cannot be saved here: ADDON_ENCRYPTION_KEY is not set on the server."),
      h("section", { class: "dept" }, h("h2", null, "Chat AI"),
        h("div", { class: "row" }, h("label", { class: "sub" }, "Provider"), llmSel),
        llmBox, fallbackRow, h("div", { class: "row" }, testBtn("Test chat AI", "/settings/test/llm"))),
      h("section", { class: "dept" }, h("h2", null, "Embeddings (document search)"),
        h("p", { class: "sub" }, "Changing the embedding model after you have added documents means re-adding them."),
        h("div", { class: "row" }, h("label", { class: "sub" }, "Provider"), embSel),
        embBox, dimsRow, h("div", { class: "row" }, testBtn("Test embeddings", "/settings/test/embedding"))),
      h("div", { class: "row" }, h("button", { type: "button", class: "ok", on: { click: () => save(collect()) } }, "Save changes"), msg));
  };
  const refreshSettings = async () => {
    if (settingsEl && view.firstChild === settingsEl) return;
    settingsEl = buildSettings(await api("GET", "/settings"), "");
    view.replaceChildren(settingsEl);
  };

  const SETUP_TAG = { ok: "ok", todo: "bad", warn: "warn", info: "" };
  const SETUP_WORD = { ok: "done", todo: "needs setup", warn: "check this", info: "info" };
  const renderSetup = (s) => h("div", { class: "list" },
    h("div", { class: "card" + (s.ready ? "" : " warn") },
      h("div", { class: "lab" }, "Setup"),
      h("div", { class: "big" }, s.ready ? "Ready" : "Almost there"),
      h("div", { class: "sub" }, s.summary)),
    s.items.map((it) => h("article", { class: "item" },
      h("div", { class: "row" },
        h("strong", null, it.title),
        h("span", { class: "tag " + (SETUP_TAG[it.state] || "") }, SETUP_WORD[it.state] || it.state),
        it.required ? h("span", { class: "tag" }, "required") : null),
      h("div", { class: "sub" }, it.detail),
      it.action ? h("div", { class: "sub" }, "What to do: " + it.action) : null,
      it.fix === "settings" ? h("div", { class: "row" }, h("button", { type: "button", on: { click: () => { tab = "settings"; armed = false; refresh(); } } }, "Open Settings")) : null)));

  // ---- Audit (admin): who did what ----
  const renderAudit = (events) => (events.length ? h("div", { class: "list" }, events.map((e) => h("article", { class: "item" },
    h("div", { class: "row" }, h("strong", null, clip(e.actor, 60)), h("span", { class: "tag" }, e.role),
      h("span", { class: "tag " + (e.status < 400 ? "ok" : "bad") }, e.status === 403 ? "refused" : String(e.status)),
      h("span", { class: "sub" }, when(e.at))),
    h("div", { class: "sub" }, e.method + " " + clip(e.path, 160)))))
    : h("p", { class: "empty" }, "Nothing recorded yet. State-changing requests by signed-in people appear here."));

  // ---- People (owner): add a person, change a role, disable, make and revoke personal keys ----
  const ROLE_LIST = ["viewer", "operator", "admin", "owner"];
  const ROLE_HELP = "viewer: overview pages. operator: also decides on actions and uploads. admin: also changes settings. owner: everything, including people.";
  const roleSelect = (value, onChange, disabled) => {
    const s = h("select", { disabled: !!disabled }, ...ROLE_LIST.map((r) => h("option", { value: r }, r)));
    s.value = value;
    if (onChange) s.addEventListener("change", () => onChange(s.value));
    return s;
  };
  const userSay = (t) => { if (userMsgEl) userMsgEl.textContent = t; };
  const userDo = async (fn, done) => {
    try { await fn(); if (done) userSay(done); } catch (e) { if (String(e.message) !== "unauthorized") userSay("Could not do that: " + clip(e.message, 160)); }
    await refreshUsers();
  };
  const confirmButton = (label, kind, action) => {
    const b = h("button", { type: "button", class: kind }, label);
    let timeout = null;
    b.addEventListener("click", async () => {
      if (!b.dataset.armed) {
        b.dataset.armed = "1";
        armed = true;
        b.textContent = "Click again to confirm";
        timeout = setTimeout(() => { delete b.dataset.armed; b.textContent = label; armed = false; }, 6000);
        return;
      }
      clearTimeout(timeout);
      armed = false;
      b.disabled = true;
      await action();
    });
    return b;
  };
  const keyRow = (u, k) => h("div", { class: "row" }, h("span", { class: "sub" }, k.prefix + "...  " + (k.label || "no label") + "  made " + ago(k.created_at) + ", last used " + (k.last_used_at ? ago(k.last_used_at) : "never")),
    confirmButton("Revoke", "ghost", () => userDo(() => api("DELETE", "/users/" + u.id + "/keys/" + k.id), "Key revoked.")));
  // Single sign-on for one person (shown only when the server has it set up): registered emails, and ending their sessions.
  const ssoSection = (u) => {
    const ids = u.identities || [];
    const email = h("input", { type: "text", placeholder: "email at the sign-in provider", maxlength: 254 });
    return h("div", { class: "step" },
      h("div", { class: "row" }, h("strong", null, "Single sign-on"), ids.length ? null : h("span", { class: "sub" }, "no email registered yet")),
      ids.map((i) => h("div", { class: "row" },
        h("span", { class: "tag " + (i.bound ? "ok" : "warn") }, i.bound ? "has signed in" : "waiting for the first sign-in"),
        h("span", null, clip(i.email, 80)),
        h("span", { class: "sub" }, i.last_login_at ? "last sign-in " + ago(i.last_login_at) : ""),
        confirmButton("Remove", "ghost", () => userDo(() => api("DELETE", "/users/" + u.id + "/identities/" + i.id), "Email removed.")))),
      u.status === "active" ? h("div", { class: "row" }, email,
        h("button", { type: "button", on: { click: () => {
          const v = email.value.trim();
          if (!v) { userSay("Type the email first."); return; }
          userDo(() => api("POST", "/users/" + u.id + "/identities", { email: v }), "Email registered. The person can now sign in with SSO.");
        } } }, "Register email"),
        confirmButton("End sessions", "ghost", () => userDo(() => api("DELETE", "/users/" + u.id + "/sessions"), "All sessions of that person ended."))) : null);
  };
  const userCard = (u) => {
    const mine = !!(me && me.user_id && me.user_id === u.id);   // you cannot lock yourself out from here
    return h("article", { class: "item" },
      h("div", { class: "row" }, h("strong", null, clip(u.name, 80)), mine ? h("span", { class: "tag" }, "you") : null,
        roleSelect(u.role, (v) => userDo(() => api("PATCH", "/users/" + u.id, { role: v }), "Role changed."), mine),
        h("span", { class: "tag " + (u.status === "active" ? "ok" : "bad") }, u.status),
        h("span", { class: "sub" }, num(u.active_keys) + " key(s), last used " + (u.last_used_at ? ago(u.last_used_at) : "never"))),
      h("div", { class: "row" },
        u.status === "active" ? h("button", { type: "button", on: { click: () => userDo(async () => {
          const r = await api("POST", "/users/" + u.id + "/keys", { label: "made in the dashboard" });
          newKey = { name: u.name, key: r.key };
          renderKeyBanner();
        }) } }, "Make a key") : null,
        mine ? null : h("button", { type: "button", class: "ghost", on: { click: () => userDo(() => api("PATCH", "/users/" + u.id, { status: u.status === "active" ? "disabled" : "active" }),
          u.status === "active" ? "Person disabled." : "Person enabled.") } }, u.status === "active" ? "Disable" : "Enable")),
      (u.keys || []).map((k) => keyRow(u, k)),
      ssoEnabled ? ssoSection(u) : null);
  };
  const renderKeyBanner = () => {
    if (!userBannerEl) return;
    if (!newKey) { userBannerEl.replaceChildren(); return; }
    userBannerEl.replaceChildren(h("section", { class: "card" }, h("h2", null, "New key for " + clip(newKey.name, 60)),
      h("p", { class: "sub" }, "Copy it now and give it to that person. It is shown only once and cannot be shown again."),
      h("pre", null, newKey.key),
      h("div", { class: "row" },
        h("button", { type: "button", on: { click: async (ev) => {
          try { await navigator.clipboard.writeText(newKey.key); ev.target.textContent = "Copied"; } catch (e) { ev.target.textContent = "Select the key and copy it yourself"; }
        } } }, "Copy"),
        h("button", { type: "button", class: "ghost", on: { click: () => { newKey = null; renderKeyBanner(); } } }, "I have copied it"))));
  };
  const buildUserForm = () => {
    const name = h("input", { type: "text", placeholder: "Name", maxlength: 80 });
    const role = roleSelect("operator");
    userMsgEl = h("span", { class: "sub" }, "");
    const btn = h("button", { type: "button", on: { click: async () => {
      if (!name.value.trim()) { userSay("Type a name first."); return; }
      btn.disabled = true;
      try { await api("POST", "/users", { name: name.value.trim(), role: role.value }); name.value = ""; userSay("Person added. Now make a key for them."); }
      catch (e) { if (String(e.message) !== "unauthorized") userSay("Could not add: " + clip(e.message, 160)); }
      btn.disabled = false;
      await refreshUsers();
    } } }, "Add person");
    return h("section", { class: "card" }, h("h2", null, "People"),
      h("p", { class: "sub" }, "Each person signs in with their own key. The shared key keeps working and counts as the owner. " + ROLE_HELP),
      h("div", { class: "row" }, name, role, btn, userMsgEl));
  };
  const refreshUsers = async () => {
    if (!userFormEl) { userFormEl = buildUserForm(); userListEl = h("div", null); userBannerEl = h("div", null); renderKeyBanner(); }
    if (view.firstChild !== userBannerEl) view.replaceChildren(userBannerEl, userFormEl, userListEl);
    const d = await api("GET", "/users");
    if (await loadSso()) {
      await Promise.all(d.users.map(async (u) => {
        try { u.identities = (await api("GET", "/users/" + u.id + "/identities")).identities || []; }
        catch (e) { if (String(e.message) === "unauthorized") throw e; u.identities = []; }
      }));
    }
    userListEl.replaceChildren(d.users.length ? h("div", { class: "list" }, d.users.map(userCard))
      : h("p", { class: "empty" }, "No named people yet. The shared key still works as the owner. Add a person, then make a key for them."));
  };

  // ---- Tenants (operator) ----
  // Only the owner of the default tenant sees this tab, on a server in multi-tenant mode. Every action is a route of its own
  // (core/tenants.py, core/tenant_data.py); nothing here builds HTML from data.
  const TENANT_PROBLEMS = { role_is_superuser: "The app connects to the database as an administrator, which skips the protection between tenants.",
    role_bypasses_rls: "The database role skips row-level security.", tables_without_policy: "Some tables have no tenant protection yet.",
    check_failed: "The check itself could not run." };
  const tenantSay = (t) => { if (tenantMsgEl) tenantMsgEl.textContent = t; };
  const tenantDo = async (fn, done) => {
    try { await fn(); if (done) tenantSay(done); } catch (e) { if (String(e.message) !== "unauthorized") tenantSay("Could not do that: " + clip(e.message, 200)); }
    await refreshTenants();
  };
  const renderTenantResult = () => {
    if (!tenantResultEl) return;
    const r = tenantResult;
    if (!r) { tenantResultEl.replaceChildren(); return; }
    const close = h("button", { type: "button", class: "ghost", on: { click: () => { tenantResult = null; renderTenantResult(); } } }, "Close");
    if (r.kind === "key") {
      tenantResultEl.replaceChildren(h("section", { class: "card" }, h("h2", null, "First owner of " + clip(r.tenant, 63)),
        h("p", { class: "sub" }, "Person: " + clip(r.name, 80) + ". Copy the key now and give it to them. It is shown only once and cannot be shown again."),
        h("pre", null, r.key),
        h("div", { class: "row" }, h("button", { type: "button", on: { click: async (ev) => {
          try { await navigator.clipboard.writeText(r.key); ev.target.textContent = "Copied"; } catch (e) { ev.target.textContent = "Select the key and copy it yourself"; }
        } } }, "Copy"), h("button", { type: "button", class: "ghost", on: { click: () => { tenantResult = null; renderTenantResult(); } } }, "I have copied it"))));
    } else if (r.kind === "export") {
      const rows = Object.entries(r.data.counts).filter(([, n]) => n > 0);
      tenantResultEl.replaceChildren(h("section", { class: "card" }, h("h2", null, "Export of " + clip(r.tenant, 63)),
        h("p", { class: "sub" }, r.data.total_rows + " rows. Left out: " + r.data.left_out + ". sha256 " + String(r.data.sha256).slice(0, 16) + " ..."),
        h("div", { class: "list" }, rows.map(([t, n]) => h("div", { class: "row" }, h("span", null, t), h("span", { class: "tag" }, String(n))))),
        h("div", { class: "row" }, h("button", { type: "button", on: { click: () => {
          const a = document.createElement("a");
          a.href = URL.createObjectURL(new Blob([JSON.stringify(r.data, null, 2)], { type: "application/json" }));
          a.download = "ragleap-tenant-" + r.tenant + "-export.json";
          a.click();
        } } }, "Download the JSON"), close)));
    } else if (r.kind === "policy") {
      buildPolicyPanel(r.tenant, close);
    } else {
      const p = r.data;
      tenantResultEl.replaceChildren(h("section", { class: "card" }, h("h2", null, (p.complete ? "Erased: " : "Not finished: ") + clip(r.tenant, 63)),
        h("p", { class: "sub" }, p.total_rows_deleted + " rows deleted. Steps: " + Object.entries(p.steps).map(([k, v]) => k + " " + v).join(", ") + "."),
        Object.keys(p.retained || {}).length ? h("p", { class: "sub" }, "Kept on purpose: " + Object.entries(p.retained).map(([k, v]) => k + " (" + v + ")").join(", ") + ". " + clip(p.retained_reason, 200)) : null,
        h("div", { class: "list" }, (p.for_the_operator || []).map((t) => h("div", { class: "sub" }, clip(t, 200)))),
        h("div", { class: "row" }, close)));
    }
  };
  // Caps and feature switches of one tenant (routes: GET and PUT /tenants/{id}/caps and /flags, operator only). The names must match
  // core/settings.py BUDGET_SETTINGS and FLAG_SETTINGS (a test compares them). Only the changed caps are sent; a blank one removes the tenant's own value.
  const CAP_FIELDS = [["BUDGET_DAILY_TOKENS", "Tokens per day"], ["BUDGET_MONTHLY_TOKENS", "Tokens per month"],
    ["BUDGET_ROLE_DAILY_TOKENS", "Tokens per day, each role"], ["BUDGET_ROLE_MONTHLY_TOKENS", "Tokens per month, each role"],
    ["BUDGET_ROLE_DAILY_OVERRIDES", "Daily, chosen roles (role=number, ...)"], ["BUDGET_ROLE_MONTHLY_OVERRIDES", "Monthly, chosen roles (role=number, ...)"]];
  const FLAG_FIELDS = [["OFFICE_FILES_ENABLED", "Office files"], ["SPELLCHECK_ENABLED", "Spell check"], ["REPORT_TEMPLATES_ENABLED", "Report templates"],
    ["RESEARCH_ENABLED", "Research"], ["SALES_ANALYSIS_ENABLED", "Sales analysis"], ["SCHEDULED_SALES_REPORTS_ENABLED", "Scheduled sales reports"],
    ["AD_DRAFTS_ENABLED", "Ad and social drafts"],
    ["MEMORY_ADMIN_ENABLED", "Skills and memory"], ["CHANNEL_DOCUMENTS_ENABLED", "Documents through chat"]];
  const buildPolicyPanel = (tid, close) => {
    const msg = h("p", { class: "sub" }, "");
    const body = h("div", { class: "list" }, h("p", { class: "sub" }, "Loading ..."));
    tenantResultEl.replaceChildren(h("section", { class: "card" }, h("h2", null, "Caps and switches: " + clip(tid, 63)),
      h("p", { class: "sub" }, "Only you, the operator, can change these; the tenant's own admins cannot. A blank cap uses the server's default. Caps are whole numbers of tokens (0 means no cap). A switch can be on, off, or follow the server's default."),
      msg, body, h("div", { class: "row" }, close)));
    const say = (text) => { msg.textContent = text; };
    const failed = (e) => { if (String(e.message) !== "unauthorized") say("Could not save: " + clip(e.message, 160)); };
    const load = async () => {
      try {
        const caps = (await api("GET", "/tenants/" + tid + "/caps")).caps;
        const flags = (await api("GET", "/tenants/" + tid + "/flags")).flags;
        const fields = CAP_FIELDS.map(([name, label]) => ({ name, label, was: caps[name].value, own: caps[name].source === "dashboard",
          input: h("input", { type: "text", maxlength: 200, value: caps[name].value }) }));
        const save = async () => {
          const values = {};
          fields.forEach((f) => { const v = f.input.value.trim(); if (v !== f.was) values[f.name] = v; });
          if (!Object.keys(values).length) { say("Nothing changed."); return; }
          try { await api("PUT", "/tenants/" + tid + "/caps", { values }); say("Saved."); await load(); } catch (e) { failed(e); }
        };
        const flagRow = ([name, label]) => {
          const f = flags[name];
          const own = f.source === "dashboard";
          const on = ["1", "true", "yes", "on"].includes(String(f.value).trim().toLowerCase());
          const set = (v) => async () => { try { await api("PUT", "/tenants/" + tid + "/flags", { values: { [name]: v } }); say("Saved."); await load(); } catch (e) { failed(e); } };
          return h("div", { class: "row" }, h("span", null, label),
            h("span", { class: "tag" }, own ? (on ? "on (own setting)" : "off (own setting)") : (on ? "on (server default)" : "off (server default)")),
            h("button", { type: "button", class: "ghost", on: { click: set("") } }, "Use default"),
            h("button", { type: "button", class: "ghost", on: { click: set("true") } }, "On"),
            h("button", { type: "button", class: "ghost", on: { click: set("false") } }, "Off"));
        };
        body.replaceChildren(h("strong", null, "Usage caps"),
          h("div", { class: "list" }, fields.map((f) => h("div", { class: "row" }, h("span", null, f.label), f.input, h("span", { class: "tag" }, f.own ? "own value" : "server default")))),
          h("div", { class: "row" }, h("button", { type: "button", on: { click: save } }, "Save the caps")),
          h("strong", null, "Feature switches"), h("div", { class: "list" }, FLAG_FIELDS.map(flagRow)));
      } catch (e) { if (String(e.message) !== "unauthorized") say("Could not load: " + clip(e.message, 160)); }
    };
    load();
  };
  const tenantCard = (t) => {
    const isDefault = t.id === "default";
    const policyButton = h("button", { type: "button", class: "ghost", on: { click: () => { tenantResult = { kind: "policy", tenant: t.id }; renderTenantResult(); } } }, "Caps and switches");
    const ownerName = h("input", { type: "text", placeholder: "Owner name", maxlength: 80 });
    const confirmText = h("input", { type: "text", placeholder: "Type: erase " + t.id, maxlength: 80 });
    const sub = h("div", { class: "sub" }, (t.name ? clip(t.name, 80) + " | " : "") + "created " + ago(t.created_at));
    if (isDefault) return h("div", { class: "card" }, h("div", { class: "row" }, h("strong", null, t.id), h("span", { class: "tag" }, t.status)), sub,
      h("div", { class: "sub" }, "The operator's own tenant. It cannot be suspended or erased here."), h("div", { class: "row" }, policyButton));
    return h("div", { class: "card" }, h("div", { class: "row" }, h("strong", null, t.id), h("span", { class: "tag" }, t.status)), sub,
      h("div", { class: "row" }, ownerName, h("button", { type: "button", on: { click: () => tenantDo(async () => {
        if (!ownerName.value.trim()) throw new Error("type the owner's name first");
        const r = await api("POST", "/tenants/" + t.id + "/owner", { name: ownerName.value.trim() });
        tenantResult = { kind: "key", tenant: t.id, name: r.owner.name, key: r.key };
        renderTenantResult();
      }) } }, "Make the first owner")),
      h("div", { class: "row" },
        t.status === "active" ? confirmButton("Suspend", "ghost", () => tenantDo(() => api("POST", "/tenants/" + t.id + "/suspend"), "Suspended. Its people are refused until you resume it."))
          : h("button", { type: "button", on: { click: () => tenantDo(() => api("POST", "/tenants/" + t.id + "/resume"), "Resumed.") } }, "Resume"),
        h("button", { type: "button", class: "ghost", on: { click: () => tenantDo(async () => {
          tenantResult = { kind: "export", tenant: t.id, data: await api("GET", "/tenants/" + t.id + "/export") };
          renderTenantResult();
        }) } }, "Export"), policyButton),
      t.status === "suspended" ? h("div", { class: "row" }, confirmText, confirmButton("Erase for good", "ghost", () => tenantDo(async () => {
        const r = await api("POST", "/tenants/" + t.id + "/erase", { confirm: confirmText.value.trim() });
        tenantResult = { kind: "erase", tenant: t.id, data: r };
        renderTenantResult();
      }))) : h("div", { class: "sub" }, "To erase a tenant, suspend it first. Export it before you erase it."));
  };
  const buildTenantForm = () => {
    const id = h("input", { type: "text", placeholder: "id, like acme", maxlength: 63 });
    const name = h("input", { type: "text", placeholder: "Name", maxlength: 120 });
    tenantMsgEl = h("span", { class: "sub" }, "");
    const btn = h("button", { type: "button", on: { click: async () => {
      if (!id.value.trim() || !name.value.trim()) { tenantSay("Type an id and a name first."); return; }
      btn.disabled = true;
      try { await api("POST", "/tenants", { id: id.value.trim(), name: name.value.trim() }); id.value = ""; name.value = ""; tenantSay("Tenant made. Now make its first owner."); }
      catch (e) { if (String(e.message) !== "unauthorized") tenantSay("Could not make it: " + clip(e.message, 200)); }
      btn.disabled = false;
      await refreshTenants();
    } } }, "Make a tenant");
    return h("section", { class: "card" }, h("h2", null, "Tenants"),
      h("p", { class: "sub" }, "Each tenant is one customer with its own people, documents and settings. A suspended tenant is refused at sign-in; nothing is deleted. Erasing is for good."),
      h("div", { class: "row" }, id, name, btn, tenantMsgEl));
  };
  const refreshTenants = async () => {
    if (!tenantFormEl) { tenantFormEl = buildTenantForm(); tenantListEl = h("div", null); tenantResultEl = h("div", null); renderTenantResult(); }
    if (view.firstChild !== tenantResultEl) view.replaceChildren(tenantResultEl, tenantFormEl, tenantListEl);
    const d = await api("GET", "/tenants");
    let guard = null;
    try { guard = await api("GET", "/tenant/rls"); } catch (e) { if (String(e.message) === "unauthorized") throw e; }
    const safety = !guard ? null : guard.ok ? h("div", { class: "sub" }, "Tenant protection in the database is in force. Other tenants can be served.")
      : h("div", { class: "card" }, h("strong", null, "Other tenants are refused until this is fixed"),
        (guard.problems || []).map((p) => h("div", { class: "sub" }, TENANT_PROBLEMS[p] || clip(p, 80))));
    tenantListEl.replaceChildren(safety, d.tenants.length ? h("div", { class: "list" }, d.tenants.map(tenantCard)) : h("p", { class: "empty" }, "No tenants yet."));
  };

  const refresh = async () => {
    if (armed || !view) return;
    try {
      const ov = await api("GET", "/overview");
      const n = ov.pending_approvals || 0;
      if (tabButtons.approvals) tabButtons.approvals.textContent = n ? "Approvals (" + n + ")" : "Approvals";
      Object.keys(tabButtons).forEach((id) => tabButtons[id].classList.toggle("on", id === tab));
      let content;
      if (tab === "overview") content = renderOverview(ov);
      else if (tab === "approvals") content = renderApprovals((await api("GET", "/autonomy/pending")).pending);
      else if (tab === "runs") content = renderRuns((await api("GET", "/agent-runs?limit=60")).runs);
      else if (tab === "employees") content = renderOrg(await api("GET", "/org"));
      else if (tab === "tasks") { await refreshTasks(); content = null; }
      else if (tab === "documents") { await refreshDocuments(); content = null; }
      else if (tab === "files") content = renderFiles(await api("GET", "/file-grants"), (await api("GET", "/autonomy/log?limit=200")).log);
      else if (tab === "proactive") { await refreshProactive(); content = null; }
      else if (tab === "skills" || tab === "memory") { await refreshMem(tab); content = null; }
      else if (tab === "writing") { await refreshWriting(); content = null; }
      else if (tab === "sales") { await refreshSales(); content = null; }
      else if (tab === "sources") { await refreshSources(); content = null; }
      else if (tab === "settings") { await refreshSettings(); content = null; }
      else if (tab === "audit") content = renderAudit((await api("GET", "/audit?limit=200")).events);
      else if (tab === "users") { await refreshUsers(); content = null; }
      else if (tab === "tenants") { await refreshTenants(); content = null; }
      else if (tab === "setup") content = renderSetup(await api("GET", "/setup/status"));
      else content = renderLog((await api("GET", "/autonomy/log?limit=60")).log);
      if (content) view.replaceChildren(content);
      stamp.textContent = "updated " + new Date().toLocaleTimeString();
    } catch (e) {
      if (String(e.message) !== "unauthorized") stamp.textContent = "error: " + clip(e.message, 80);
    }
  };

  const buildShell = () => {
    root.replaceChildren();
    stamp = h("span", { class: "stamp" }, "");
    const nav = h("nav", null);
    TABS.filter(([id]) => canSee(id)).forEach(([id, label]) => {
      const b = h("button", { type: "button", class: "tab", on: { click: () => { tab = id; armed = false; refresh(); } } }, label);
      tabButtons[id] = b;
      nav.appendChild(b);
    });
    view = h("main", null);
    add(root, h("header", null, h("strong", null, "RagLeap AI Office"), nav, stamp,
      me ? h("span", { class: "sub" }, "Signed in as " + clip(me.name, 40) + " (" + me.role + ")") : null,
      key.startsWith("rls_") ? h("button", { type: "button", class: "ghost", on: { click: signOut } }, "Sign out") : null,
      h("button", { type: "button", class: "ghost", on: { click: () => lock("") } }, "Lock")));
    add(root, view);
  };

  const start = async () => {
    root.replaceChildren(h("p", { class: "empty" }, "Connecting..."));
    try { await api("GET", "/overview"); } catch (e) {
      if (String(e.message) !== "unauthorized") showLogin("Could not reach the server: " + clip(e.message, 100));
      return;
    }
    try { me = await api("GET", "/me"); } catch (e) { if (String(e.message) === "unauthorized") return; me = null; }
    if (!canSee(tab)) tab = "overview";
    buildShell();
    if (canSee("setup")) {
      try { const s = await api("GET", "/setup/status"); if (!s.ready) tab = "setup"; } catch (e) { /* the checklist is optional */ }
    }
    await refresh();
    if (timer) clearInterval(timer);
    timer = setInterval(refresh, 10000);
  };

  if (key) start(); else showLogin("");
})();
