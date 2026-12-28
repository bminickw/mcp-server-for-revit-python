/* Spatial BIM Remote — phone app logic (no build step, plain ES2019) */
(() => {
  "use strict";

  // ------------------------------------------------------------------ utils
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const fmt = (n) => (typeof n === "number" ? n.toLocaleString() : esc(n));
  // Case- and accent-insensitive text for search ("Lével" matches "level").
  const norm = (s) => String(s == null ? "" : s).normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

  const TOKEN_KEY = "revit_remote_token";
  const state = {
    token: localStorage.getItem(TOKEN_KEY) || "",
    status: null,
    model: null,
    currentView: null,
    views: null,
    viewFilter: "all",
    elements: [],
    elementSource: "view",
    elementFilter: "all",
    elementsMeta: null,
    document: null,
    recent: [],
    conversationId: localStorage.getItem("revit_remote_conversation") || null,
    chatBusy: false,
    assistant: null,
  };

  // Accept ?token= from the pairing link, then hide it from the URL.
  const params = new URLSearchParams(location.search);
  if (params.get("token")) {
    state.token = params.get("token");
    localStorage.setItem(TOKEN_KEY, state.token);
    history.replaceState(null, "", location.pathname);
  }

  function toast(message, kind = "", { sticky = false } = {}) {
    const host = $("#toasts");
    // Rapid taps (toggling several switches) must not pile up: keep the newest two.
    const old = $$(".toast:not(.sticky)", host);
    while (old.length > 1) old.shift().remove();
    const el = document.createElement("div");
    el.className = "toast " + kind + (sticky ? " sticky" : "");
    el.textContent = message;
    host.appendChild(el);
    const dismiss = () => el.remove();
    if (!sticky) setTimeout(dismiss, 3600);
    return dismiss;
  }

  class ApiError extends Error {
    constructor(message, status, payload) { super(message); this.status = status; this.payload = payload; }
  }

  async function api(path, options = {}) {
    const headers = Object.assign({ Authorization: "Bearer " + state.token }, options.headers || {});
    if (options.body && typeof options.body !== "string") {
      options.body = JSON.stringify(options.body);
      headers["Content-Type"] = "application/json";
    }
    let res;
    try {
      res = await fetch(path, Object.assign({}, options, { headers }));
    } catch (e) {
      throw new ApiError("Can't reach the workstation. Check Wi-Fi / VPN.", 0, null);
    }
    if (res.status === 401) { showPair("That token was not accepted."); throw new ApiError("Unauthorized", 401, null); }
    const type = res.headers.get("content-type") || "";
    if (!type.includes("json")) {
      if (!res.ok) throw new ApiError("HTTP " + res.status, res.status, null);
      return res;
    }
    const data = await res.json();
    if (!res.ok) throw new ApiError(data.error || "Request failed", res.status, data);
    return data;
  }

  // ------------------------------------------------------------------ pairing
  function showPair(error) {
    $("#pair").classList.remove("hidden");
    $("#pair-error").textContent = error || "";
    $("#pair-token").value = "";
  }
  $("#pair-save").addEventListener("click", async () => {
    const value = $("#pair-token").value.trim();
    if (!value) return;
    // Only remember the token once the workstation has accepted it.
    const previous = state.token;
    state.token = value;
    try {
      await api("/api/status");
      localStorage.setItem(TOKEN_KEY, value);
      $("#pair").classList.add("hidden");
      toast("Paired", "ok");
      boot();
    } catch (e) {
      state.token = previous;
      $("#pair-error").textContent = e.status === 401 ? "That token was not accepted." : e.message;
    }
  });

  // ------------------------------------------------------------------ navigation
  function showScreen(name) {
    $$(".screen").forEach((s) => s.classList.toggle("active", s.id === "screen-" + name));
    $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.screen === name));
    if (name === "views" && !state.views) loadViews();
    if (name === "elements" && !state.elementsMeta) loadElements();
    if (name === "chat") setTimeout(() => $("#chat-log").scrollTop = $("#chat-log").scrollHeight, 50);
    window.scrollTo(0, 0);
  }
  $$(".tab").forEach((t) => t.addEventListener("click", () => showScreen(t.dataset.screen)));

  // ------------------------------------------------------------------ status / home
  function setStatus(status) {
    state.status = status;
    const pill = $("#status-pill");
    pill.classList.toggle("ok", !!status.connected);
    pill.classList.toggle("bad", !status.connected);
    $("#status-text").textContent = status.connected ? "Connected" : "Offline";
    $("#doc-title").textContent = status.connected ? (status.document_title || "Untitled") : (status.error ? "Revit not reachable" : "No document");

    const kv = $("#connection-kv");
    const rows = [];
    rows.push(row("Revit", status.revit_version || (status.connected ? "Running" : "Not found")));
    rows.push(row("Document", status.document_title || "—"));
    rows.push(row("Routes port", status.active_port ? String(status.active_port) : "—"));
    if (!status.connected && status.error) rows.push(`<div class="muted small">${esc(status.error)}</div>`);
    kv.innerHTML = rows.join("");

    const inst = $("#instances-row");
    // Show the switcher with several instances, or when the pinned one is unreachable but another Revit is.
    if (status.instances && (status.instances.length > 1 || (!status.connected && status.instances.length))) {
      inst.classList.remove("hidden");
      inst.innerHTML = `<div class="card-title" style="margin-top:12px">Revit instances</div><div class="chips scroll-x">` +
        status.instances.map((i) => `<button class="chip ${i.is_active ? "active" : ""}" data-port="${i.port}">${esc(i.document || "no document")} <span class="n">:${i.port}</span></button>`).join("") + `</div>`;
      $$("[data-port]", inst).forEach((b) => b.addEventListener("click", async () => {
        try { await api("/api/instances/select", { method: "POST", body: { port: Number(b.dataset.port) } }); toast("Switched instance", "ok"); refreshAll(); }
        catch (e) { toast(e.message, "bad"); }
      }));
    } else inst.classList.add("hidden");

    const info = status.assistant || {};
    state.assistant = info;
    $("#chat-availability").textContent = info.available ? `Model: ${info.model}` : (info.reason || "Assistant unavailable");
    $("#chat-availability").classList.toggle("warn", !info.available);
    // Keep the composer usable but make the problem obvious before a message is sent.
    $("#chat-text").placeholder = info.available ? "Message Claude…" : "Claude unavailable on the workstation";
  }

  const row = (k, v, cls = "") => `<div class="row"><span class="k">${esc(k)}</span><span class="v ${cls}">${v == null ? "—" : fmt(v)}</span></div>`;

  function renderModel(model) {
    state.model = model;
    const p = model.project_info || {};
    $("#project-kv").innerHTML = [
      row("Name", p.name), row("Number", p.number), row("Client", p.client), row("File", p.file_name),
      row("Views / sheets", `${fmt((model.documentation || {}).total_views)} / ${fmt((model.documentation || {}).sheets_count)}`),
    ].join("");

    const h = model.model_health || {};
    $("#health-stats").innerHTML = [
      stat(h.total_warnings, "Warnings", h.total_warnings > 0 ? "warn" : "ok"),
      stat(h.critical_warnings, "Errors", h.critical_warnings > 0 ? "bad" : "ok"),
      stat(h.unplaced_rooms, "Unplaced rooms", h.unplaced_rooms > 0 ? "warn" : "ok"),
    ].join("");

    const cats = (model.element_summary || {}).by_category || {};
    const entries = Object.entries(cats).filter(([, n]) => n > 0).sort((a, b) => b[1] - a[1]);
    $("#category-chips").innerHTML = entries.length
      ? entries.map(([k, n]) => `<span class="chip">${esc(k.replace(/_/g, " "))} <span class="n">${fmt(n)}</span></span>`).join("")
      : `<div class="muted">No elements counted</div>`;

    const levels = ((model.spatial_organization || {}).levels || []).slice().sort((a, b) => (b.elevation || 0) - (a.elevation || 0));
    $("#levels-list").innerHTML = levels.length ? levels.map((l) =>
      `<div class="item"><div class="body"><div class="t">${esc(l.name)}</div></div><div class="right">${typeof l.elevation === "number" ? l.elevation.toFixed(2) + " ft" : esc(l.elevation)}</div></div>`).join("")
      : `<div class="muted">No levels</div>`;

    const links = (model.linked_models || {}).models || [];
    $("#card-links").classList.toggle("hidden", links.length === 0);
    $("#links-list").innerHTML = links.map((l) =>
      `<div class="item"><div class="ico">⛓</div><div class="body"><div class="t">${esc(l.name)}</div><div class="s">${esc(l.status)}${l.is_pinned ? " · pinned" : ""}</div></div></div>`).join("");
  }
  const stat = (n, label, cls) => `<div class="stat ${cls}"><div class="n">${n == null ? "—" : fmt(n)}</div><div class="l">${label}</div></div>`;

  function renderCurrentView(view) {
    state.currentView = view;
    const v = view || {};
    $("#current-view-kv").innerHTML = [
      `<div class="big">${esc(v.view_name || "—")}</div>`,
      row("Type", (v.view_type || "").replace(/([a-z])([A-Z])/g, "$1 $2")),
      row("Scale", v.scale ? "1 : " + v.scale : "—"),
      row("Detail", v.detail_level), row("Discipline", v.discipline),
    ].join("");
  }

  function renderDocument(info) {
    state.document = info;
    const kv = $("#document-kv");
    if (!info) { kv.innerHTML = `<div class="muted">No document open. Pick a recent model below or open another.</div>`; return; }
    const badges = [];
    if (info.is_cloud) badges.push(`<span class="badge cloud">☁ Cloud workshared</span>`);
    else if (info.is_workshared) badges.push(`<span class="badge central">Workshared</span>`);
    else badges.push(`<span class="badge">Local file</span>`);
    if (info.is_detached) badges.push(`<span class="badge detached">Detached</span>`);
    const rows = [`<div class="big">${esc(info.document_title || "Untitled")}</div>`, `<div>${badges.join("")}</div>`];
    if (info.is_cloud && info.cloud) {
      rows.push(row("Region", info.cloud.region));
      rows.push(row("Project", info.cloud.project_guid, "mono"));
      rows.push(row("Model", info.cloud.model_guid, "mono"));
    } else if (info.central_path) rows.push(row("Central", info.central_path, "mono"));
    else if (info.file_path) rows.push(row("Path", info.file_path, "mono"));
    if (info.username) rows.push(row("Revit user", info.username));
    kv.innerHTML = rows.join("");
  }

  function renderRecent(models) {
    state.recent = models || [];
    const list = $("#recent-list");
    const current = state.document;
    const rows = state.recent.filter((m) => !(current && m.kind === "cloud" && current.cloud && m.cloud && m.cloud.model_guid === current.cloud.model_guid)
      && !(current && m.file_path && (m.file_path === current.file_path || m.file_path === current.central_path)));
    if (!rows.length) { list.innerHTML = state.recent.length ? "" : `<div class="muted small" style="padding:8px 2px">Models you open will be listed here for one-tap reopening.</div>`; return; }
    list.innerHTML = `<div class="card-title" style="margin:12px 0 4px">Recent</div>` + rows.map((m) =>
      `<div class="item"><div class="ico">${m.kind === "cloud" ? "☁" : m.kind === "central" ? "⇅" : "▫"}</div><div class="body"><div class="t">${esc(m.title)}</div><div class="s">${m.kind === "cloud" ? esc(m.cloud.region) + " · " + esc(m.cloud.model_guid.slice(0, 8)) + "…" : esc(m.file_path)}</div></div><button class="act" data-open-key="${esc(m.key)}">Open</button><button class="icon-btn small" data-forget="${esc(m.key)}" aria-label="Remove from recent">✕</button></div>`).join("");
    $$("[data-forget]", list).forEach((b) => b.addEventListener("click", async (ev) => {
      ev.stopPropagation();
      try { const r = await api("/api/models/forget", { method: "POST", body: { key: b.dataset.forget } }); state.recent = r.models || state.recent.filter((x) => x.key !== b.dataset.forget); renderRecent(state.recent); }
      catch (e) { toast(e.message, "bad"); }
    }));
    $$("[data-open-key]", list).forEach((b) => b.addEventListener("click", () => {
      const m = state.recent.find((x) => x.key === b.dataset.openKey);
      confirmSheet(`Open “${m.title}”?`, m.kind === "cloud" ? "Revit will open this cloud model from Autodesk Construction Cloud / BIM 360 using the account signed in on the workstation. Large models can take a few minutes." : "Revit will open this file on the workstation.", "Open in Revit", () => openModel({ key: m.key }));
    }));
  }

  async function openModel(payload) {
    const dismiss = toast("Opening in Revit… this can take a while", "", { sticky: true });
    try {
      const r = await api("/api/document/open", { method: "POST", body: payload });
      dismiss();
      toast(r.message || ("Opened " + (r.document_title || "")), "ok");
      state.views = null; state.elementsMeta = null;
      await refreshAll();
    } catch (e) { dismiss(); toast(e.message, "bad"); }
  }

  $("#btn-open-model").addEventListener("click", () => {
    openSheet(`
      <h2>Open a model</h2>
      <div class="segmented"><button class="seg active" data-mode="cloud">Cloud (ACC / BIM 360)</button><button class="seg" data-mode="file">File path</button></div>
      <div id="open-cloud">
        <p class="sub">Paste the GUIDs from an ACC model link, or ask Claude for them while the model is open (get_document_info). Revit on the workstation must be signed in to Autodesk.</p>
        <div class="field"><label>Region</label><input id="op-region" value="US" placeholder="US, EMEA, AUS or APAC"></div>
        <div class="field"><label>Project GUID</label><input id="op-project" placeholder="xxxxxxxx-xxxx-…" autocapitalize="off" spellcheck="false"></div>
        <div class="field"><label>Model GUID</label><input id="op-model" placeholder="xxxxxxxx-xxxx-…" autocapitalize="off" spellcheck="false"></div>
      </div>
      <div id="open-file" class="hidden">
        <div class="field"><label>Path on the workstation (local, network or Revit Server)</label><input id="op-path" placeholder="C:\\Projects\\Tower\\Tower_Central.rvt" autocapitalize="off" spellcheck="false"></div>
        <p class="sub">A central file is opened through a local copy in your Documents folder, like Revit's own Open dialog.</p>
        <label class="check"><input type="checkbox" id="op-newlocal"> Create a fresh local copy (rename my old one)</label>
      </div>
      <label class="check"><input type="checkbox" id="op-closews"> Open with all worksets closed (faster)</label>
      <label class="check"><input type="checkbox" id="op-detach"> Detach from central</label>
      <label class="check"><input type="checkbox" id="op-audit"> Audit on open</label>
      <button class="btn" id="op-go">Open in Revit</button>
    `);
    let mode = "cloud";
    $$(".seg", $("#sheet-body")).forEach((b) => b.addEventListener("click", () => { mode = b.dataset.mode; $$(".seg", $("#sheet-body")).forEach((x) => x.classList.toggle("active", x === b)); $("#open-cloud").classList.toggle("hidden", mode !== "cloud"); $("#open-file").classList.toggle("hidden", mode !== "file"); }));
    $("#op-go").addEventListener("click", () => {
      const payload = { detach: $("#op-detach").checked, audit: $("#op-audit").checked, close_worksets: $("#op-closews").checked };
      if (mode === "cloud") {
        payload.cloud = { region: $("#op-region").value.trim() || "US", project_guid: $("#op-project").value.trim(), model_guid: $("#op-model").value.trim() };
        if (!payload.cloud.project_guid || !payload.cloud.model_guid) { toast("Project and model GUIDs are required", "bad"); return; }
        payload.cloud.project_guid = payload.cloud.project_guid.replace(/[{}]/g, ""); payload.cloud.model_guid = payload.cloud.model_guid.replace(/[{}]/g, "");
        const GUID = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
        if (!GUID.test(payload.cloud.project_guid)) { toast("Project GUID should look like 8-4-4-4-12 hex digits", "bad"); $("#op-project").focus(); return; }
        if (!GUID.test(payload.cloud.model_guid)) { toast("Model GUID should look like 8-4-4-4-12 hex digits", "bad"); $("#op-model").focus(); return; }
      } else {
        payload.file_path = $("#op-path").value.trim();
        payload.new_local = $("#op-newlocal").checked;
        if (!payload.file_path) { toast("Enter a file path", "bad"); return; }
      }
      closeSheet();
      openModel(payload);
    });
  });

  async function refreshAll() {
    try { setStatus(await api("/api/status")); } catch (e) { if (e.status !== 401) toast(e.message, "bad"); return; }
    const recent = api("/api/models/recent").catch(() => ({ models: [] }));
    if (!state.status.connected) { renderDocument(null); renderRecent((await recent).models); return; }
    const results = await Promise.allSettled([api("/api/model"), api("/api/views/current"), api("/api/document")]);
    if (results[0].status === "fulfilled") renderModel(results[0].value); else toast(results[0].reason.message, "bad");
    if (results[1].status === "fulfilled") renderCurrentView(results[1].value.view_info); else renderCurrentView(null);
    renderDocument(results[2].status === "fulfilled" ? results[2].value : null);
    renderRecent((await recent).models);
  }

  $$(".qa").forEach((b) => b.addEventListener("click", async () => {
    const action = b.dataset.action;
    try {
      if (action === "refresh") { toast("Refreshing…"); await refreshAll(); state.views = null; state.elementsMeta = null; }
      else if (action === "save") { const r = await api("/api/document/save", { method: "POST", body: {} }); toast(r.message || "Saved", "ok"); }
      else if (action === "sync") { confirmSheet("Synchronize with central?", "Relinquishes all and syncs with the comment “Synced from Spatial BIM Remote”.", "Sync now", async () => { const r = await api("/api/document/sync", { method: "POST", body: {} }); toast(r.message || "Synced", "ok"); }); }
      else if (action === "view") { if (state.currentView) openViewer(state.currentView.view_name); else toast(noViewReason(), "bad"); }
      else if (action === "visibility") { if (state.currentView) openVisibility(state.currentView.view_name); else toast(noViewReason(), "bad"); }
    } catch (e) { toast(e.message, "bad"); }
  }));
  $("#btn-open-current").addEventListener("click", () => state.currentView && openViewer(state.currentView.view_name));

  // ------------------------------------------------------------------ views
  const VIEW_LABELS = { floor_plans: "Plans", ceiling_plans: "Ceilings", elevations: "Elevations", sections: "Sections", "3d_views": "3D", drafting_views: "Drafting", schedules: "Schedules", other: "Other" };
  const VIEW_ICONS = { floor_plans: "▦", ceiling_plans: "▤", elevations: "▥", sections: "◫", "3d_views": "⬡", drafting_views: "✎", schedules: "☰", other: "▫" };

  async function loadViews() {
    $("#views-list").innerHTML = `<div class="muted pad">Loading views…</div>`;
    try { state.views = (await api("/api/views")).views_by_type || {}; renderViews(); }
    catch (e) { $("#views-list").innerHTML = `<div class="muted pad">${esc(e.message)}</div>`; }
  }
  function renderViews() {
    const groups = state.views || {};
    const q = norm($("#views-search").value.trim());
    const filters = Object.keys(groups).filter((k) => groups[k].length);
    $("#views-filters").innerHTML = [`<button class="chip ${state.viewFilter === "all" ? "active" : ""}" data-f="all">All</button>`]
      .concat(filters.map((k) => `<button class="chip ${state.viewFilter === k ? "active" : ""}" data-f="${k}">${VIEW_LABELS[k] || k} <span class="n">${groups[k].length}</span></button>`)).join("");
    $$("[data-f]", $("#views-filters")).forEach((b) => b.addEventListener("click", () => { state.viewFilter = b.dataset.f; renderViews(); }));

    let html = "";
    for (const key of filters) {
      if (state.viewFilter !== "all" && state.viewFilter !== key) continue;
      const names = groups[key].filter((n) => !q || norm(n).includes(q));
      if (!names.length) continue;
      html += `<div class="group-head">${VIEW_LABELS[key] || key}</div>`;
      html += names.map((n) => {
        const active = state.currentView && state.currentView.view_name === n;
        return `<button class="item" data-view="${esc(n)}"><div class="ico">${VIEW_ICONS[key] || "▫"}</div><div class="body"><div class="t">${esc(n)}</div>${active ? `<div class="s">Active in Revit</div>` : ""}</div><span class="chev">›</span></button>`;
      }).join("");
    }
    $("#views-list").innerHTML = html || `<div class="muted pad">No views match.</div>`;
    $$("[data-view]", $("#views-list")).forEach((b) => b.addEventListener("click", () => openViewer(b.dataset.view)));
  }
  $("#views-search").addEventListener("input", renderViews);
  $("#views-refresh").addEventListener("click", loadViews);

  // ------------------------------------------------------------------ image viewer (pinch / pan)
  const viewer = { name: null, scale: 1, x: 0, y: 0, pointers: new Map(), start: null };
  const vImg = $("#viewer-img");
  // ---- overlays & the back button ------------------------------------------
  // Each open overlay pushes a history entry so the Android back button (or a
  // swipe-back) closes it instead of leaving the app.
  const overlayOpen = {
    viewer: () => !$("#viewer").classList.contains("hidden"),
    sheet: () => !$("#sheet").classList.contains("hidden"),
  };
  // A programmatic close hides at once and then unwinds its history entry; the
  // popstate that follows is ignored. An open requested while that unwind is in
  // flight is pushed afterwards, so quick close-then-open sequences stay in sync.
  let unwinding = 0;
  let pendingPush = null;
  function pushOverlay(name) {
    if (unwinding) { pendingPush = name; return; }
    if (!(history.state && history.state.overlay === name)) history.pushState({ overlay: name }, "");
  }
  function popOverlay(name, hide) {
    hide();
    if (history.state && history.state.overlay === name) { unwinding++; history.back(); }
  }
  window.addEventListener("popstate", () => {
    if (unwinding) {
      unwinding--;
      if (!unwinding && pendingPush) { const n = pendingPush; pendingPush = null; pushOverlay(n); }
      return;
    }
    // Close only the topmost overlay: a sheet can sit on top of the viewer.
    if (overlayOpen.sheet()) hideSheet();
    else if (overlayOpen.viewer()) hideViewer();
  });
  function showViewer() {
    $("#viewer").classList.remove("hidden");
    document.body.style.overflow = "hidden";
    pushOverlay("viewer");
  }
  function hideViewer() { $("#viewer").classList.add("hidden"); document.body.style.overflow = ""; }
  function closeViewer() { popOverlay("viewer", hideViewer); }

  function openViewer(name) {
    viewer.name = name;
    $("#viewer-title").textContent = name;
    showViewer();
    loadViewerImage();
  }
  async function loadViewerImage() {
    $("#viewer-spinner").classList.remove("hidden");
    $("#viewer-error").classList.add("hidden");
    vImg.classList.add("hidden");
    resetTransform();
    try {
      const res = await api("/api/views/image?name=" + encodeURIComponent(viewer.name));
      const blob = await res.blob();
      if (vImg.src.startsWith("blob:")) URL.revokeObjectURL(vImg.src);
      vImg.src = URL.createObjectURL(blob);
      vImg.onload = () => { $("#viewer-spinner").classList.add("hidden"); vImg.classList.remove("hidden"); };
      $("#viewer-error").classList.add("hidden");
    } catch (e) {
      $("#viewer-spinner").classList.add("hidden");
      const box = $("#viewer-error");
      box.innerHTML = `<p>${esc(e.message)}</p><button class="btn secondary small" id="viewer-retry">Try again</button>`;
      box.classList.remove("hidden");
      $("#viewer-retry").addEventListener("click", loadViewerImage);
    }
  }
  function resetTransform() { viewer.scale = 1; viewer.x = 0; viewer.y = 0; applyTransform(); }
  function applyTransform() { vImg.style.transform = `translate(${viewer.x}px, ${viewer.y}px) scale(${viewer.scale})`; }
  const stage = $("#viewer-stage");
  stage.addEventListener("pointerdown", (e) => {
    if (e.target.closest("button")) return; // let the retry button take the tap
    try { stage.setPointerCapture(e.pointerId); } catch (err) { /* pointer already gone */ }
    viewer.pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    viewer.start = snapshot();
  });
  stage.addEventListener("pointermove", (e) => {
    if (!viewer.pointers.has(e.pointerId)) return;
    viewer.pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    const pts = Array.from(viewer.pointers.values());
    const s = viewer.start;
    if (!s) return;
    if (pts.length === 1 && s.pts.length === 1) {
      viewer.x = s.x + (pts[0].x - s.pts[0].x);
      viewer.y = s.y + (pts[0].y - s.pts[0].y);
    } else if (pts.length >= 2 && s.pts.length >= 2) {
      const d0 = dist(s.pts[0], s.pts[1]), d1 = dist(pts[0], pts[1]);
      const factor = Math.min(Math.max((d1 / d0) * s.scale, 1) / s.scale, 8 / s.scale);
      const c0 = mid(s.pts[0], s.pts[1]), c1 = mid(pts[0], pts[1]);
      const rect = stage.getBoundingClientRect();
      const px = c0.x - rect.left - s.x, py = c0.y - rect.top - s.y;
      viewer.scale = s.scale * factor;
      viewer.x = s.x + (c1.x - c0.x) - px * (factor - 1);
      viewer.y = s.y + (c1.y - c0.y) - py * (factor - 1);
    }
    applyTransform();
  });
  const endPointer = (e) => { viewer.pointers.delete(e.pointerId); viewer.start = viewer.pointers.size ? snapshot() : null; if (viewer.scale <= 1.02) resetTransform(); };
  stage.addEventListener("pointerup", endPointer);
  stage.addEventListener("pointercancel", endPointer);
  let lastTap = 0;
  stage.addEventListener("click", () => { const now = Date.now(); if (now - lastTap < 300) { if (viewer.scale > 1) resetTransform(); else { viewer.scale = 2.5; viewer.x = -stage.clientWidth * 0.75; viewer.y = -stage.clientHeight * 0.75; applyTransform(); } } lastTap = now; });
  const snapshot = () => ({ pts: Array.from(viewer.pointers.values()), x: viewer.x, y: viewer.y, scale: viewer.scale });
  const dist = (a, b) => Math.hypot(a.x - b.x, a.y - b.y);
  const mid = (a, b) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 });
  $("#viewer-close").addEventListener("click", closeViewer);
  $("#viewer-reload").addEventListener("click", loadViewerImage);
  $("#viewer-activate").addEventListener("click", async () => {
    try { const r = await api("/api/views/activate", { method: "POST", body: { view_name: viewer.name } }); toast(r.message || "Activated", "ok"); const cv = await api("/api/views/current"); renderCurrentView(cv.view_info); state.elementsMeta = null; }
    catch (e) { toast(e.message, "bad"); }
  });
  $("#viewer-visibility").addEventListener("click", () => openVisibility(viewer.name));
  $("#viewer-ask").addEventListener("click", () => { $("#viewer-close").click(); showScreen("chat"); $("#chat-text").value = `Looking at the view "${viewer.name}": `; $("#chat-text").focus(); });

  // ------------------------------------------------------------------ elements
  const CAT_ICONS = { Walls: "▭", Doors: "▯", Windows: "◫", Floors: "▬", Rooms: "⌂", Furniture: "⌸", Columns: "▮", Ceilings: "▔", Roofs: "⌃", Stairs: "≡", "Plumbing Fixtures": "⚲", "Lighting Fixtures": "✧" };
  // Element lists are capped at 800 rows. For small views the search box and
  // category chips filter locally; once the server reports more matches than
  // it returned, they re-query the server so a 100,000-element view stays
  // searchable from the phone.
  const ELEMENT_PAGE = 800;
  let elementsRequest = 0;
  let elementsSearchTimer = null;

  function elementFilters() {
    const q = $("#elements-search").value.trim();
    const filters = {};
    if (q) filters.search = q;
    if (state.elementFilter && state.elementFilter !== "all") filters.category = state.elementFilter;
    return filters;
  }

  async function loadElements({ keepFilter = false } = {}) {
    const seq = ++elementsRequest;
    if (!keepFilter) state.elementFilter = "all";
    const filters = keepFilter ? elementFilters() : {};
    if (!state.elements || !state.elements.length) $("#elements-list").innerHTML = `<div class="muted pad">Loading…</div>`;
    else $("#elements-meta").textContent = "Searching…";
    try {
      let r;
      if (state.elementSource === "view") {
        r = await api("/api/views/current/elements", { method: "POST", body: Object.assign({ limit: ELEMENT_PAGE, include_levels: true }, filters) });
      } else {
        const qs = new URLSearchParams(Object.assign({ limit: String(ELEMENT_PAGE) }, filters));
        r = await api("/api/selection?" + qs.toString());
      }
      if (seq !== elementsRequest) return; // a newer request superseded this one
      const total = state.elementSource === "view" ? r.total_elements : r.count;
      const matched = typeof r.matched_elements === "number" ? r.matched_elements : (r.elements || []).length;
      const returned = typeof r.returned_elements === "number" ? r.returned_elements : (r.elements || []).length;
      const truncated = !!r.truncated || matched > returned;
      state.elements = r.elements || [];
      let counts = r.category_counts;
      if (!counts) { counts = {}; state.elements.forEach((e) => { counts[e.category || "Other"] = (counts[e.category || "Other"] || 0) + 1; }); }
      const where = state.elementSource === "view" ? `in “${r.view_name}”` : "selected in Revit";
      const filtered = !!(filters.search || filters.category);
      const text = filtered ? `${fmt(matched)} match${matched === 1 ? "" : "es"} of ${fmt(total)} ${where}` : `${fmt(total)} elements ${where}`;
      state.elementsMeta = { text, counts, truncated, total, matched, remote: filtered || truncated };
      renderElements();
    } catch (e) {
      if (seq !== elementsRequest) return;
      $("#elements-list").innerHTML = `<div class="muted pad">${esc(e.message)}</div>`;
      state.elementsMeta = { text: "", counts: {}, truncated: false, remote: false };
      state.elements = [];
    }
  }

  function onElementsSearch() {
    // The list may have been invalidated by a chat turn or a view change; reload it rather than render stale state.
    if (!state.elementsMeta) { clearTimeout(elementsSearchTimer); elementsSearchTimer = setTimeout(() => { elementsSearchTimer = null; loadElements({ keepFilter: true }); }, 350); return; }
    renderElements();
    if (!state.elementsMeta.remote) return;
    clearTimeout(elementsSearchTimer);
    elementsSearchTimer = setTimeout(() => { elementsSearchTimer = null; loadElements({ keepFilter: true }); }, 350);
  }

  function renderElements() {
    if (!state.elementsMeta) return;  // nothing loaded yet (or invalidated); loadElements renders when it lands
    const q = norm($("#elements-search").value.trim());
    const counts = Object.entries(state.elementsMeta.counts || {}).sort((a, b) => b[1] - a[1]);
    $("#elements-meta").textContent = state.elementsMeta.text;
    $("#elements-filters").innerHTML = [`<button class="chip ${state.elementFilter === "all" ? "active" : ""}" data-c="all">All</button>`]
      .concat(counts.map(([c, n]) => `<button class="chip ${state.elementFilter === c ? "active" : ""}" data-c="${esc(c)}">${esc(c)} <span class="n">${fmt(n)}</span></button>`)).join("");
    $$("[data-c]", $("#elements-filters")).forEach((b) => b.addEventListener("click", () => {
      state.elementFilter = b.dataset.c;
      if (state.elementsMeta.remote) loadElements({ keepFilter: true }); else renderElements();
    }));

    const matching = state.elements.filter((e) => (state.elementFilter === "all" || e.category === state.elementFilter) &&
      (!q || [e.name, e.category, e.level, e.type_name, String(e.element_id)].some((f) => f && norm(f).includes(q))));
    const rows = matching.slice(0, 400);
    // How many the user could reach: the server's match count when the list came back capped, else what is loaded.
    const reachable = state.elementsMeta.remote ? Math.max(state.elementsMeta.matched || 0, matching.length) : matching.length;
    if (reachable > rows.length) $("#elements-meta").textContent = `${state.elementsMeta.text} · showing the first ${rows.length}, search or filter to narrow`;
    if (!matching.length && state.elementsMeta.remote && elementsSearchTimer) {
      $("#elements-list").innerHTML = `<div class="muted pad">Searching…</div>`;
      return;
    }
    $("#elements-list").innerHTML = rows.length ? rows.map((e) =>
      `<button class="item" data-id="${e.element_id}"><div class="ico">${CAT_ICONS[e.category] || "▫"}</div><div class="body"><div class="t">${esc(e.name || e.type_name || "Element")}</div><div class="s">${esc(e.category || "")}${e.level ? " · " + esc(e.level) : ""}</div></div><div class="right">#${e.element_id}</div></button>`).join("")
      : `<div class="muted pad">${state.elementSource === "selection" ? "Nothing is selected in Revit." : "No elements match."}</div>`;
    $$("[data-id]", $("#elements-list")).forEach((b) => b.addEventListener("click", () => openElement(Number(b.dataset.id))));
  }
  $("#elements-search").addEventListener("input", onElementsSearch);
  $("#elements-refresh").addEventListener("click", () => loadElements({ keepFilter: true }));
  $$(".seg").forEach((b) => b.addEventListener("click", () => { $$(".seg").forEach((x) => x.classList.toggle("active", x === b)); state.elementSource = b.dataset.source; loadElements(); }));

  // ------------------------------------------------------------------ bottom sheet
  function openSheet(html) {
    $("#sheet-body").innerHTML = html;
    $("#sheet").classList.remove("hidden");
    $("#sheet-backdrop").classList.remove("hidden");
    pushOverlay("sheet");
  }
  function hideSheet() { $("#sheet").classList.add("hidden"); $("#sheet-backdrop").classList.add("hidden"); }
  function closeSheet() { popOverlay("sheet", hideSheet); }
  $("#sheet-backdrop").addEventListener("click", closeSheet);
  let sheetY = null;
  $("#sheet").addEventListener("touchstart", (e) => { sheetY = e.touches[0].clientY; }, { passive: true });
  $("#sheet").addEventListener("touchend", (e) => { if (sheetY != null && e.changedTouches[0].clientY - sheetY > 90 && $("#sheet-body").scrollTop === 0) closeSheet(); sheetY = null; });

  function confirmSheet(title, text, label, action, danger = false) {
    openSheet(`<h2>${esc(title)}</h2><p class="sub">${esc(text)}</p><div class="btn-row"><button class="btn secondary" id="cf-no">Cancel</button><button class="btn ${danger ? "danger" : ""}" id="cf-yes">${esc(label)}</button></div>`);
    $("#cf-no").addEventListener("click", closeSheet);
    $("#cf-yes").addEventListener("click", async () => { closeSheet(); try { await action(); } catch (e) { toast(e.message, "bad"); } });
  }

  // ------------------------------------------------------------------ visibility sheet
  // Worksets, view filters, Revit links and categories for one view. Every
  // mutation re-renders from the server's answer, so the sheet always shows
  // what Revit actually did, and the viewer image is refreshed if it is open.
  const VIS_TABS = [["worksets", "Worksets"], ["filters", "Filters"], ["links", "Links"], ["model", "Model"], ["annotation", "Annotation"]];
  const vis = { view: null, tab: "worksets", search: "", data: {}, busy: false };

  // Why there is no view to act on: Revit offline, no document, or just no view yet.
  function noViewReason() {
    if (state.status && !state.status.connected) return "Revit is not connected";
    if (state.status && !state.status.document_title) return "No document is open in Revit";
    return "No active view yet. Pull down to refresh.";
  }
  function visSwitch(on, attrs, label) {
    return `<button type="button" class="switch ${on ? "on" : ""}" role="switch" aria-checked="${on ? "true" : "false"}" aria-label="${esc(label || "")}" ${attrs}><span class="knob"></span></button>`;
  }
  function visTri(value, attrs) {
    return `<div class="tri" ${attrs}>` + [["visible", "Show"], ["hidden", "Hide"], ["default", "Auto"]].map(([v, l]) =>
      `<button type="button" class="${value === v ? "active" : ""}" data-v="${v}">${l}</button>`).join("") + `</div>`;
  }
  // The sheet may have been closed or replaced while a request was in flight.
  function visOpen() { return !!$("#vis-body") && !$("#sheet").classList.contains("hidden"); }
  function visSetBody(html) { const b = $("#vis-body"); if (b) b.innerHTML = html; }
  function visNote(text) { return `<p class="sub vis-note">${esc(text)}</p>`; }

  function openVisibility(viewName, tab) {
    vis.view = viewName; vis.tab = tab || vis.tab || "worksets"; vis.search = ""; vis.data = {};
    openSheet(`
      <h2>Visibility</h2>
      <div class="sub" id="vis-sub">${esc(viewName)}</div>
      <div class="chips scroll-x" id="vis-tabs" role="tablist" aria-label="Visibility">${VIS_TABS.map(([k, l]) => `<button class="chip ${vis.tab === k ? "active" : ""}" role="tab" aria-selected="${vis.tab === k ? "true" : "false"}" data-vt="${k}">${l}</button>`).join("")}</div>
      <div id="vis-body"><div class="skeleton"></div><div class="skeleton" style="width:60%"></div></div>
    `);
    $$("[data-vt]", $("#vis-tabs")).forEach((b) => b.addEventListener("click", () => {
      vis.tab = b.dataset.vt; vis.search = "";
      $$("[data-vt]", $("#vis-tabs")).forEach((x) => { x.classList.toggle("active", x === b); x.setAttribute("aria-selected", x === b ? "true" : "false"); });
      loadVisTab();
    }));
    loadVisTab();
  }

  document.addEventListener("visibilitychange", () => {
    // Not while a change is in flight, and not over the unload confirmation.
    if (document.visibilityState === "visible" && visOpen() && $("#vis-tabs") && !vis.busy && !$("#vcf-yes")) loadVisTab({ silent: true });
  });

  function visEndpoint(tab) {
    if (tab === "worksets") return "/api/worksets";
    if (tab === "filters") return "/api/view/filters";
    if (tab === "links") return "/api/links";
    return "/api/view/categories";
  }

  async function loadVisTab(opts) {
    const tab = vis.tab, view = vis.view;
    const silent = !!(opts && opts.silent);  // a background refresh: keep the current list on failure
    if (!silent) visSetBody(`<div class="skeleton"></div><div class="skeleton" style="width:60%"></div>`);
    try {
      const r = await api(visEndpoint(tab) + "?view_name=" + encodeURIComponent(view));
      if (vis.tab !== tab || vis.view !== view || !visOpen()) return;
      vis.data[tab === "annotation" ? "model" : tab] = r;
      if (tab === "model" || tab === "annotation") vis.data.categories = r;
      renderVisTab();
    } catch (e) {
      if (vis.tab !== tab || !visOpen()) return;
      if (silent) toast("Could not refresh: " + e.message, "bad");
      else visSetBody(`<p class="sub">${esc(e.message)}</p>`);
    }
  }

  function renderVisTab() {
    const tab = vis.tab;
    if (tab === "worksets") return renderWorksets(vis.data.worksets);
    if (tab === "filters") return renderFilters(vis.data.filters);
    if (tab === "links") return renderLinks(vis.data.links);
    return renderCategories(vis.data.categories, tab);
  }

  async function visMutate(path, body, apply) {
    if (vis.busy) return;
    vis.busy = true; $("#vis-body").classList.add("busy");
    try {
      const r = await api(path, { method: "POST", body: Object.assign({ view_name: vis.view }, body) });
      apply(r);
      if (visOpen()) renderVisTab();
      if (r.errors && r.errors.length) {
        // Revit did part of it: say what it refused, not just what it did.
        const first = r.errors[0].error || "could not be changed";
        toast(`${r.message ? r.message + " · " : ""}${r.errors.length} skipped: ${first}`, "bad");
      } else if (r.message) toast(r.message, "ok");
      if (!$("#viewer").classList.contains("hidden") && viewer.name === vis.view) loadViewerImage();
    } catch (e) { toast(e.message, "bad"); }
    finally { vis.busy = false; const b = $("#vis-body"); if (b) b.classList.remove("busy"); }
  }

  // ---- worksets ----
  function renderWorksets(d) {
    if (!d) return;
    if (d.workshared === false) return visSetBody(visNote(d.message || "This model is not workshared, so it has no worksets."));
    const locked = !!d.locked_by_template;
    const rows = (d.worksets || []).map((w) => {
      const sub = [w.is_active ? "Active workset" : null, w.owner ? "Owned by " + w.owner : null, !w.is_open ? "Closed" : null].filter(Boolean).join(" · ");
      return `<div class="vis-row ${w.is_open ? "" : "dim"}" data-ws="${w.workset_id}">
        <div class="vis-main">
          <div class="vis-name">${esc(w.name)}</div>
          <div class="vis-sub">${esc(sub || "Open")}${w.is_open && !w.is_active ? ` · <button type="button" class="link-btn" data-ws-active="${w.workset_id}">Make active</button>` : ""}</div>
        </div>
        <div class="vis-ctl">
          <label class="vis-lbl">Open ${visSwitch(w.is_open, `data-ws-open="${w.workset_id}" ${w.is_active ? "disabled title=\"The active workset stays open\"" : ""}`, "Open " + w.name)}</label>
          <label class="vis-lbl">In view ${visTri(w.view_visibility || "default", `data-ws-vis="${w.workset_id}" ${locked || !w.is_open ? 'data-locked="1"' : ""}`)}</label>
        </div>
      </div>`;
    }).join("");
    visSetBody(`${locked ? visNote("Workset visibility in this view is controlled by its view template. Open/close still works.") : ""}
      <div class="vis-list">${rows || visNote("No user worksets.")}</div>
      <p class="sub vis-help">Open/closed applies to the whole model. Show/Hide/Auto applies to “${esc(vis.view)}” only; Auto follows the workset's global setting.</p>`);
    $$("[data-ws-open]").forEach((b) => b.addEventListener("click", () => {
      const id = Number(b.dataset.wsOpen), on = !b.classList.contains("on");
      visMutate("/api/worksets/open", { workset_ids: [id], open: on }, (r) => { vis.data.worksets.worksets = r.worksets || vis.data.worksets.worksets; });
    }));
    $$("[data-ws-active]").forEach((b) => b.addEventListener("click", () => {
      const id = Number(b.dataset.wsActive);
      visMutate("/api/worksets/active", { workset_id: id }, () => { vis.data.worksets.worksets.forEach((w) => { w.is_active = w.workset_id === id; }); });
    }));
    $$("[data-ws-vis]").forEach((group) => $$("button", group).forEach((b) => b.addEventListener("click", () => {
      if (group.dataset.locked) { toast(locked ? "Controlled by the view template" : "Open the workset first", "bad"); return; }
      const id = Number(group.dataset.wsVis);
      visMutate("/api/worksets/visibility", { workset_ids: [id], visibility: b.dataset.v }, (r) => { vis.data.worksets.worksets = r.worksets || vis.data.worksets.worksets; });
    })));
  }

  // ---- view filters ----
  function renderFilters(d) {
    if (!d) return;
    // Controls are inert when the template owns the filters or the view takes no overrides at all.
    const locked = !!d.locked_by_template || d.overrides_allowed === false;
    // Only a plain hex colour goes into an inline style; anything else is treated as "no colour".
    const hex = (c) => (/^#[0-9a-f]{6}$/i.test(c || "") ? c : null);
    const swatch = (f) => { const line = hex(f.line_color), fill = hex(f.fill_color); return line || fill ? `<span class="swatch" style="background:${fill || "transparent"};border-color:${line || "var(--line-strong)"}"></span>` : `<span class="swatch none"></span>`; };
    const rows = (d.filters || []).map((f) => `<div class="vis-row ${f.enabled ? "" : "dim"}">
        <div class="vis-main">
          <div class="vis-name">${swatch(f)}${esc(f.name)}</div>
          <div class="vis-sub">${f.kind === "selection" ? "Selection filter" : "Rule-based"}${f.halftone ? " · halftone" : ""}${f.visible ? "" : " · elements hidden"}</div>
        </div>
        <div class="vis-ctl">
          <label class="vis-lbl">Enable ${visSwitch(f.enabled, `data-f-enabled="${f.filter_id}" ${locked ? "disabled" : ""}`, "Enable " + f.name)}</label>
          <label class="vis-lbl">Visible ${visSwitch(f.visible, `data-f-visible="${f.filter_id}" ${locked ? "disabled" : ""}`, "Show " + f.name)}</label>
          <button type="button" class="icon-btn small" data-f-remove="${f.filter_id}" aria-label="Remove ${esc(f.name)} from view" ${locked ? "disabled" : ""}>✕</button>
        </div>
      </div>`).join("");
    const avail = (d.available_filters || []);
    visSetBody(`${d.locked_by_template ? visNote("Filters in this view are controlled by its view template. Edit the template in Revit to change them.") : ""}
      ${d.overrides_allowed === false ? visNote("This view does not support graphic overrides, so filters cannot be applied here.") : ""}
      <div class="vis-list">${rows || visNote("No filters applied to this view.")}</div>
      <h3>Add a filter</h3>
      <div class="chip-grid">${avail.length ? avail.map((f) => `<button class="chip" data-f-add="${f.filter_id}" ${locked ? "disabled" : ""}>+ ${esc(f.name)}</button>`).join("") : `<span class="muted">Every filter in the model is already applied.</span>`}</div>
      <p class="sub vis-help">Enable turns the filter's overrides on or off. Visible shows or hides the elements it matches. Changes apply to “${esc(vis.view)}” only.</p>`);
    const apply = (r) => { vis.data.filters = r; };
    $$("[data-f-enabled]").forEach((b) => b.addEventListener("click", () => visMutate("/api/view/filters/set", { filter_id: Number(b.dataset.fEnabled), enabled: !b.classList.contains("on") }, apply)));
    $$("[data-f-visible]").forEach((b) => b.addEventListener("click", () => visMutate("/api/view/filters/set", { filter_id: Number(b.dataset.fVisible), visible: !b.classList.contains("on") }, apply)));
    $$("[data-f-remove]").forEach((b) => b.addEventListener("click", () => visMutate("/api/view/filters/remove", { filter_id: Number(b.dataset.fRemove) }, apply)));
    $$("[data-f-add]").forEach((b) => b.addEventListener("click", () => visMutate("/api/view/filters/add", { filter_id: Number(b.dataset.fAdd) }, apply)));
  }

  // ---- Revit links ----
  function renderLinks(d) {
    if (!d) return;
    const locked = !!d.locked_by_template;
    const rows = (d.links || []).map((l) => `<div class="vis-row ${l.loaded ? "" : "dim"}">
        <div class="vis-main">
          <div class="vis-name">${esc(l.name)}</div>
          <div class="vis-sub">${esc(l.status || (l.loaded ? "Loaded" : "Unloaded"))}${l.nested ? " · nested" : ""}${l.path ? " · " + esc(l.path) : ""}</div>
        </div>
        <div class="vis-ctl">
          <label class="vis-lbl">Loaded ${visSwitch(l.loaded, `data-l-load="${l.link_id}" ${l.nested ? "disabled" : ""}`, "Load " + l.name)}</label>
          <label class="vis-lbl">In view ${visSwitch(!!l.visible_in_view, `data-l-vis="${l.link_id}" ${locked || !l.loaded ? "disabled" : ""}`, "Show " + l.name)}</label>
        </div>
      </div>`).join("");
    visSetBody(`${locked ? visNote("Link visibility in this view is controlled by its view template. Load/unload still works.") : ""}
      ${d.links_category_hidden ? visNote("The RVT Links category is hidden in this view; showing a link turns it back on.") : ""}
      <div class="vis-list">${rows || visNote("This model has no Revit links.")}</div>
      <p class="sub vis-help">Loaded applies to the whole model (like Manage Links). In view shows or hides the link in “${esc(vis.view)}” only.</p>`);
    const apply = (r) => { vis.data.links.links = r.links || vis.data.links.links; };
    $$("[data-l-load]").forEach((b) => b.addEventListener("click", () => {
      const id = Number(b.dataset.lLoad), on = !b.classList.contains("on");
      if (!on) { const name = (vis.data.links.links.find((l) => l.link_id === id) || {}).name || "this link"; confirmSheetInline(`Unload ${name}?`, "It disappears from every view until loaded again.", "Unload", () => visMutate("/api/links/load", { link_ids: [id], load: false }, apply)); return; }
      visMutate("/api/links/load", { link_ids: [id], load: true }, apply);
    }));
    $$("[data-l-vis]").forEach((b) => b.addEventListener("click", () => visMutate("/api/links/visibility", { link_ids: [Number(b.dataset.lVis)], visible: !b.classList.contains("on") }, apply)));
  }
  // A confirmation that stays inside the visibility sheet (the sheet keeps its history entry).
  function confirmSheetInline(title, text, label, action) {
    const body = $("#vis-body");
    const keep = body.innerHTML;
    body.innerHTML = `<h3>${esc(title)}</h3><p class="sub">${esc(text)}</p><div class="btn-row"><button class="btn secondary" id="vcf-no">Cancel</button><button class="btn danger" id="vcf-yes">${esc(label)}</button></div>`;
    $("#vcf-no").addEventListener("click", () => { body.innerHTML = keep; renderVisTab(); });
    $("#vcf-yes").addEventListener("click", () => { body.innerHTML = keep; action(); });
  }

  // ---- categories ----
  function renderCategories(d, kind) {
    if (!d) return;
    const locked = !!(d.locked_by_template && d.locked_by_template[kind]);
    const all = d[kind] || [];
    const q = norm(vis.search);
    const list = all.filter((c) => !q || norm(c.name).includes(q));
    const shown = all.filter((c) => !c.hidden).length;
    const rows = list.map((c) => `<button type="button" class="vis-cat ${c.hidden ? "off" : ""}" data-cat="${c.category_id}" ${locked ? "disabled" : ""} role="switch" aria-checked="${c.hidden ? "false" : "true"}">
        <span class="box">${c.hidden ? "" : "✓"}</span><span class="vis-name">${esc(c.name)}</span>${c.subcategories ? `<span class="muted">${c.subcategories} sub</span>` : ""}
      </button>`).join("");
    visSetBody(`${locked ? visNote((kind === "model" ? "Model" : "Annotation") + " categories in this view are controlled by its view template.") : ""}
      <div class="search-row"><input type="search" id="vis-cat-search" placeholder="Search ${kind} categories…" value="${esc(vis.search)}" autocomplete="off"></div>
      <div class="vis-bulk"><span class="muted">${shown} of ${all.length} visible${q ? ` · ${list.length} match` : ""}</span><span class="spacer"></span>
        <button class="btn secondary small" id="vis-cat-show" ${locked || !list.length ? "disabled" : ""}>Show ${q ? "matches" : "all"}</button>
        <button class="btn secondary small" id="vis-cat-hide" ${locked || !list.length ? "disabled" : ""}>Hide ${q ? "matches" : "all"}</button></div>
      <div class="vis-list vis-cats">${rows || visNote("No categories match.")}</div>
      <p class="sub vis-help">Same as the ${kind === "model" ? "Model" : "Annotation"} Categories tab of Visibility/Graphics, for “${esc(vis.view)}” only.</p>`);
    const input = $("#vis-cat-search");
    input.addEventListener("input", () => { vis.search = input.value; const pos = input.selectionStart; renderCategories(d, kind); const again = $("#vis-cat-search"); again.focus(); try { again.setSelectionRange(pos, pos); } catch (e) { /* ok */ } });
    const apply = (r) => { vis.data.categories = r; };
    $$("[data-cat]").forEach((b) => b.addEventListener("click", () => visMutate("/api/view/categories/visibility", { category_ids: [Number(b.dataset.cat)], visible: b.classList.contains("off") }, apply)));
    const bulk = (visible) => visMutate("/api/view/categories/visibility", { category_ids: list.map((c) => c.category_id), visible }, apply);
    $("#vis-cat-show").addEventListener("click", () => bulk(true));
    $("#vis-cat-hide").addEventListener("click", () => bulk(false));
  }

  async function openElement(id) {
    openSheet(`<h2>Element #${id}</h2><div class="skeleton"></div><div class="skeleton" style="width:60%"></div>`);
    let info;
    try { info = await api("/api/elements/" + id); } catch (e) { openSheet(`<h2>Element #${id}</h2><p class="sub">${esc(e.message)}</p>`); return; }
    renderElementSheet(info);
  }
  function renderElementSheet(info) {
    const params = (info.parameters || []);
    const typeParams = (info.type_parameters || []);
    const paramHtml = (list, editable) => list.length ? `<div class="params">` + list.map((p, i) => {
      const canEdit = editable && !p.is_read_only;
      return `<button class="param ${canEdit ? "editable" : "ro"}" ${canEdit ? `data-p="${i}"` : "disabled"}><span class="pn">${esc(p.name)}</span><span class="pv">${p.value == null || p.value === "" ? "<span class='muted'>—</span>" : esc(p.value)}</span></button>`;
    }).join("") + `</div>` : `<p class="sub">None</p>`;

    openSheet(`
      <h2>${esc(info.name || info.type_name || "Element")}</h2>
      <div class="sub">${esc(info.category || "")}${info.type_name && info.type_name !== info.name ? " · " + esc(info.type_name) : ""}${info.level ? " · " + esc(info.level) : ""} · #${info.element_id}</div>
      <div class="btn-row">
        <button class="btn secondary small" id="el-select">Select in Revit</button>
        <button class="btn secondary small" id="el-ask">Ask Claude</button>
        <button class="btn danger small" id="el-delete">Delete</button>
      </div>
      <h3>Instance parameters · tap to edit</h3>
      ${paramHtml(params, true)}
      <h3>Type parameters</h3>
      ${paramHtml(typeParams, false)}
    `);
    $("#el-select").addEventListener("click", async () => { try { await api("/api/selection", { method: "POST", body: { element_ids: [info.element_id], show: true } }); toast("Selected and zoomed in Revit", "ok"); } catch (e) { toast(e.message, "bad"); } });
    $("#el-ask").addEventListener("click", () => { closeSheet(); showScreen("chat"); $("#chat-text").value = `About element ${info.element_id} (${info.category || ""} "${info.name || ""}"): `; $("#chat-text").focus(); });
    $("#el-delete").addEventListener("click", () => confirmSheet(`Delete element #${info.element_id}?`, "This removes the element and anything that depends on it. You can undo in Revit.", "Delete", async () => {
      const r = await api("/api/elements/delete", { method: "POST", body: { element_ids: [info.element_id] } }); toast(r.message || "Deleted", "ok"); state.elementsMeta = null; loadElements();
    }, true));
    $$("[data-p]", $("#sheet-body")).forEach((b) => b.addEventListener("click", () => editParameter(info, params[Number(b.dataset.p)])));
  }
  function editParameter(info, p) {
    const isYesNo = p.storage_type === "Integer" && (p.value === "Yes" || p.value === "No");
    openSheet(`
      <h2>${esc(p.name)}</h2>
      <div class="sub">${esc(info.name || "")} · #${info.element_id} · ${esc(p.storage_type)}</div>
      ${isYesNo ? `<div class="btn-row"><button class="btn secondary" data-v="Yes">Yes</button><button class="btn secondary" data-v="No">No</button></div>` :
        `<div class="edit-row"><input id="pv-input" value="${esc(p.value == null ? "" : p.value)}" placeholder="${p.storage_type === "Double" ? "e.g. 10' 6\" or 3200 mm" : "New value"}" autocapitalize="off"></div>
         <div class="btn-row"><button class="btn secondary" id="pv-cancel">Cancel</button><button class="btn" id="pv-save">Save</button></div>`}
    `);
    const save = async (value) => {
      try {
        const r = await api("/api/elements/parameter", { method: "POST", body: { element_ids: [info.element_id], parameter_name: p.name, value } });
        toast(r.message || "Updated", "ok");
        openElement(info.element_id);
      } catch (e) { toast((e.payload && e.payload.revit && e.payload.revit.results && e.payload.revit.results[0] && e.payload.revit.results[0].error) || e.message, "bad"); }
    };
    if (isYesNo) $$("[data-v]", $("#sheet-body")).forEach((b) => b.addEventListener("click", () => save(b.dataset.v === "Yes" ? 1 : 0)));
    else {
      $("#pv-cancel").addEventListener("click", () => openElement(info.element_id));
      $("#pv-save").addEventListener("click", () => save($("#pv-input").value));
      $("#pv-input").addEventListener("keydown", (e) => { if (e.key === "Enter") save($("#pv-input").value); });
      setTimeout(() => $("#pv-input").focus(), 50);
    }
  }

  // ------------------------------------------------------------------ settings
  $("#btn-settings").addEventListener("click", () => {
    const s = state.status || {};
    openSheet(`
      <h2>Settings</h2>
      <div class="kv">${row("Server", location.origin)}${row("Revit", s.revit_version || "—")}${row("Assistant", state.assistant && state.assistant.available ? state.assistant.model : "unavailable")}</div>
      <h3>Console · IronPython inside Revit</h3>
      <div class="field"><textarea id="code-input" placeholder="print(doc.Title)"></textarea></div>
      <button class="btn secondary" id="code-run">Run code</button>
      <div class="console-out hidden" id="code-out"></div>
      <h3>Pairing</h3>
      <div class="field"><label>Token</label><input id="token-input" value="${esc(state.token)}" autocapitalize="off"></div>
      <div class="btn-row"><button class="btn secondary" id="token-save">Update token</button><button class="btn danger" id="token-forget">Forget this phone</button></div>
      <p class="muted small">Spatial BIM Remote ${navigator.standalone || matchMedia("(display-mode: standalone)").matches ? "is installed as an app." : "can be installed: Share → Add to Home Screen."}</p>
    `);
    $("#code-run").addEventListener("click", async () => {
      const out = $("#code-out"); out.classList.remove("hidden"); out.textContent = "Running…";
      try { const r = await api("/api/code", { method: "POST", body: { code: $("#code-input").value } }); out.textContent = r.output || JSON.stringify(r, null, 2); }
      catch (e) {
        const r = (e.payload && e.payload.revit) || {};
        const parts = [];
        if (r.partial_output) parts.push(r.partial_output.trimEnd(), "");
        parts.push(r.traceback || r.error || e.message);
        if (r.hints && r.hints.length) parts.push("", "Hints:", ...r.hints.map((h) => "• " + h));
        out.textContent = parts.join("\n");
      }
    });
    $("#token-save").addEventListener("click", () => { state.token = $("#token-input").value.trim(); localStorage.setItem(TOKEN_KEY, state.token); closeSheet(); boot(); });
    $("#token-forget").addEventListener("click", () => { localStorage.removeItem(TOKEN_KEY); state.token = ""; closeSheet(); showPair(""); });
  });

  // ------------------------------------------------------------------ chat
  const chatLog = $("#chat-log");
  const chatText = $("#chat-text");
  const chatSend = $("#chat-send");
  chatText.addEventListener("input", () => { chatText.style.height = "auto"; chatText.style.height = Math.min(chatText.scrollHeight, 140) + "px"; });
  chatText.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey && !/Mobi|Android/i.test(navigator.userAgent)) { e.preventDefault(); $("#chat-form").requestSubmit(); } });
  $$(".suggestion").forEach((b) => b.addEventListener("click", () => { chatText.value = b.textContent; $("#chat-form").requestSubmit(); }));
  $("#chat-new").addEventListener("click", async () => {
    if (state.conversationId) { try { await api("/api/assistant/reset", { method: "POST", body: { conversation_id: state.conversationId } }); } catch (e) { /* ignore */ } }
    state.conversationId = null; localStorage.removeItem("revit_remote_conversation");
    $$(".msg, .tool, .chat-img", chatLog).forEach((n) => n.remove());
    $("#chat-empty").classList.remove("hidden");
    toast("New conversation");
  });

  function addBubble(cls, text) {
    const el = document.createElement("div");
    el.className = "msg " + cls;
    el.textContent = text;
    chatLog.appendChild(el);
    scrollChat();
    return el;
  }
  function addTool(ev) {
    const el = document.createElement("details");
    el.className = "tool";
    el.dataset.toolId = ev.id;
    el.innerHTML = `<summary><span>🔧</span><span class="tn">${esc(ev.name)}</span><span class="state">running…</span></summary><div class="tbody">${esc(JSON.stringify(ev.input || {}, null, 1))}</div>`;
    chatLog.appendChild(el);
    scrollChat();
  }
  function finishTool(ev) {
    const el = chatLog.querySelector(`[data-tool-id="${ev.tool_use_id}"]`);
    if (!el) return;
    el.querySelector(".state").textContent = ev.is_error ? "error" : "done";
    if (ev.is_error) el.classList.add("err");
    if (ev.text) el.querySelector(".tbody").textContent += "\n\n→ " + ev.text;
  }
  function addImage(ev) {
    const el = document.createElement("div");
    el.className = "chat-img";
    el.innerHTML = `<img src="data:${ev.media_type};base64,${ev.data}" alt="Revit view">`;
    el.addEventListener("click", () => { $("#viewer-title").textContent = "From Claude"; showViewer(); $("#viewer-spinner").classList.add("hidden"); resetTransform(); vImg.src = el.querySelector("img").src; vImg.classList.remove("hidden"); viewer.name = null; });
    chatLog.appendChild(el);
    scrollChat();
  }
  const scrollChat = () => { chatLog.scrollTop = chatLog.scrollHeight; };

  $("#chat-form").addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = chatText.value.trim();
    if (!text || state.chatBusy) return;
    if (state.assistant && state.assistant.available === false) { toast(state.assistant.reason || "Assistant unavailable", "bad"); return; }
    chatText.value = ""; chatText.style.height = "auto";
    $("#chat-empty").classList.add("hidden");
    addBubble("user", text);
    state.chatBusy = true; chatSend.disabled = true;
    let current = null;
    try {
      const res = await fetch("/api/assistant/chat", { method: "POST", headers: { Authorization: "Bearer " + state.token, "Content-Type": "application/json" }, body: JSON.stringify({ message: text, conversation_id: state.conversationId }) });
      if (res.status === 401) { showPair("Token rejected"); return; }
      if (!res.ok) { const d = await res.json().catch(() => ({})); addBubble("error", d.error || "Request failed"); return; }
      const reader = res.body.getReader();
      const decoder = new TextDecoder();
      let buffer = "";
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buffer += decoder.decode(value, { stream: true });
        let idx;
        while ((idx = buffer.indexOf("\n")) >= 0) {
          const line = buffer.slice(0, idx).trim(); buffer = buffer.slice(idx + 1);
          if (!line) continue;
          let ev; try { ev = JSON.parse(line); } catch (err) { continue; }
          if (ev.type === "conversation") { state.conversationId = ev.conversation_id; localStorage.setItem("revit_remote_conversation", ev.conversation_id); }
          else if (ev.type === "text_delta") { if (!current) current = addBubble("assistant typing", ""); current.textContent += ev.text; scrollChat(); }
          else if (ev.type === "text") { if (current) { current.textContent = ev.text; current.classList.remove("typing"); } else addBubble("assistant", ev.text); current = null; }
          else if (ev.type === "tool_use") { if (current) { current.classList.remove("typing"); current = null; } addTool(ev); }
          else if (ev.type === "tool_result") finishTool(ev);
          else if (ev.type === "image") { finishTool({ tool_use_id: ev.tool_use_id, text: "(image below)" }); addImage(ev); }
          else if (ev.type === "error") addBubble("error", ev.message);
        }
      }
      if (current) current.classList.remove("typing");
    } catch (err) {
      addBubble("error", "Connection lost: " + err.message);
    } finally {
      state.chatBusy = false; chatSend.disabled = false;
      // Model changes may have happened; refresh lightweight state in the background.
      state.elementsMeta = null; api("/api/views/current").then((cv) => renderCurrentView(cv.view_info)).catch(() => {});
      // If the user is looking at the Elements list, bring it up to date too (the turn may have selected, edited or deleted).
      if ($("#screen-elements").classList.contains("active")) loadElements({ keepFilter: true });
    }
  });

  // ------------------------------------------------------------------ boot
  async function boot() {
    if (!state.token) { showPair(""); return; }
    $("#pair").classList.add("hidden");
    await refreshAll();
  }
  boot();
  setInterval(() => { if (!document.hidden && state.token && !state.chatBusy) api("/api/status").then(setStatus).catch(() => {}); }, 15000);
  document.addEventListener("visibilitychange", () => { if (!document.hidden && state.token) refreshAll(); });
  // The hosted browser-only demo ships no service worker and does not live at the site root.
  if ("serviceWorker" in navigator && window.isSecureContext && !window.__HOSTED_DEMO__) {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  }
})();
