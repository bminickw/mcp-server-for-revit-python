/* Revit Remote: in-browser demo backend.
 *
 * The real app talks to remote.py on the workstation, which talks to Revit.
 * This hosted copy has neither, so this script answers every /api/* request
 * itself from a recorded sample model (static/demo-data.json and the view
 * images beside it). Nothing here is used when the app runs for real.
 */
(() => {
  window.__HOSTED_DEMO__ = true;  // app.js skips the service worker: there is none here
  // ---- storage guard: sandboxed frames may refuse localStorage ----------------
  const mem = {};
  let storage;
  try { storage = window.localStorage; storage.getItem("x"); }
  catch (e) {
    storage = { getItem: (k) => (k in mem ? mem[k] : null), setItem: (k, v) => { mem[k] = String(v); }, removeItem: (k) => { delete mem[k]; } };
    try { Object.defineProperty(window, "localStorage", { value: storage, configurable: true }); } catch (e2) { /* ignore */ }
  }
  try { if (!storage.getItem("revit_remote_token")) storage.setItem("revit_remote_token", "demo"); } catch (e) { /* ignore */ }

  const DATA_URL = "static/demo-data.json";
  let dataPromise = null;
  const load = () => (dataPromise = dataPromise || fetch(DATA_URL).then((r) => r.json()).then((d) => {
    d.elements.forEach((e) => { e.deleted = false; });
    d.recent = [];
    d.document = JSON.parse(JSON.stringify(d.document_info));
    return d;
  }));

  const json = (obj, status = 200) => new Response(JSON.stringify(obj), { status, headers: { "Content-Type": "application/json" } });
  const revitError = (message, payload, status = 502) => json({ error: message, revit: payload || null }, status);
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const live = (d) => d.elements.filter((e) => !e.deleted);
  const findEl = (d, id) => d.elements.find((e) => e.element_id === Number(id) && !e.deleted);
  const allViews = (d) => Object.values(d.views.views_by_type).flat();

  async function pngBase64(path) {
    const buf = await (await fetch(path)).arrayBuffer();
    let s = ""; const bytes = new Uint8Array(buf);
    for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(s);
  }

  function viewInfo(d) {
    const name = d.active_view;
    const t = d.views.views_by_type;
    const type = t["3d_views"].includes(name) ? "ThreeD" : t.sections.includes(name) ? "Section" : t.elevations.includes(name) ? "Elevation"
      : t.ceiling_plans.includes(name) ? "CeilingPlan" : t.schedules.includes(name) ? "Schedule" : t.drafting_views.includes(name) ? "DraftingView" : "FloorPlan";
    const fam = { ThreeD: "3D View", Section: "Section", Elevation: "Elevation", CeilingPlan: "Ceiling Plan", Schedule: "Schedule", DraftingView: "Drafting View", FloorPlan: "Floor Plan" }[type];
    return Object.assign({}, d.view_info, { view_name: name, view_type: type, view_family_type: fam, view_id: 7001 + allViews(d).indexOf(name) });
  }

  function rememberDoc(d) {
    const info = d.document;
    let entry = null;
    if (info.is_cloud && info.cloud) entry = { kind: "cloud", title: info.document_title, cloud: info.cloud, key: "cloud:" + info.cloud.project_guid.toLowerCase() + ":" + info.cloud.model_guid.toLowerCase() };
    else if (info.central_path || info.file_path) { const p = info.central_path || info.file_path; entry = { kind: info.is_workshared ? "central" : "file", title: info.document_title, file_path: p, key: "file:" + p.toLowerCase() }; }
    if (!entry) return;
    d.recent = [Object.assign(entry, { last_opened: Date.now() / 1000 })].concat(d.recent.filter((m) => m.key !== entry.key)).slice(0, 25);
  }

  function openDocument(d, body) {
    let payload = body;
    if (body.key) {
      const m = d.recent.find((x) => x.key === body.key);
      if (!m) return json({ error: "Unknown recent model" }, 404);
      payload = m.cloud ? { cloud: m.cloud } : { file_path: m.file_path };
    }
    const cloud = payload.cloud || (payload.project_guid && payload.model_guid ? { region: payload.region || "US", project_guid: payload.project_guid, model_guid: payload.model_guid } : null);
    let result;
    if (cloud) {
      if (!cloud.project_guid || !cloud.model_guid) return json({ error: "project_guid and model_guid are required for a cloud model" }, 400);
      if (![cloud.project_guid, cloud.model_guid].every((g) => /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(String(g).replace(/[{}]/g, "")))) return json({ error: "project_guid/model_guid is not a valid GUID (expected 8-4-4-4-12 hex digits)" }, 400);
      d.document = { status: "success", document_title: "Cloud Model " + cloud.model_guid.slice(0, 4).toUpperCase() + ".rvt", file_path: "", is_workshared: true, is_cloud: true, is_detached: false, is_family: false, cloud: cloud, central_path: null, username: "demo-user", revit_version: d.status.revit_version };
      result = { status: "success", document_title: d.document.document_title, is_workshared: true, is_cloud: true, cloud, message: "Cloud model opened (demo)." };
    } else if (payload.file_path) {
      const path = payload.file_path.trim();
      const name = path.replace(/\\/g, "/").split("/").pop();
      const workshared = /central/i.test(name) && !body.detach;
      let title = name.replace(/\.rvt$/i, "");
      title = workshared ? title.replace(/_Central/i, "") + "_demo-user.rvt" : body.detach ? title + "_detached.rvt" : name;
      d.document = { status: "success", document_title: title, file_path: path, is_workshared: workshared, is_cloud: false, is_detached: !!body.detach, is_family: false, cloud: null, central_path: workshared ? path : null, username: "demo-user", revit_version: d.status.revit_version };
      result = { status: "success", document_title: title, file_path: path, is_workshared: workshared, is_cloud: false, central_path: d.document.central_path, detached: !!body.detach,
        message: workshared ? "Workshared document opened. New local copy created at C:\\Users\\demo-user\\Documents\\" + title + "." : body.detach ? "Document opened detached from central model." : "Document opened (demo)." };
    } else return json({ error: "Provide file_path, cloud GUIDs, or a recent model key" }, 400);
    d.status.document_title = d.document.document_title;
    if (!body.detach) rememberDoc(d);
    return json(result);
  }

  // ---- scripted assistant ------------------------------------------------------------
  function chat(d, body) {
    const text = (body.message || "").toLowerCase();
    const enc = new TextEncoder();
    const stream = new ReadableStream({
      async start(controller) {
        const emit = (ev) => controller.enqueue(enc.encode(JSON.stringify(ev) + "\n"));
        const tool = async (name, input, resultText, image) => {
          const id = "demo_" + Math.random().toString(36).slice(2, 10);
          emit({ type: "tool_use", id, name, input });
          await sleep(500);
          if (image) emit({ type: "image", tool_use_id: id, media_type: "image/png", data: await pngBase64(image) });
          else emit({ type: "tool_result", tool_use_id: id, name, text: resultText.slice(0, 4000), is_error: false });
        };
        const say = async (message) => {
          for (const w of message.split(" ")) { emit({ type: "text_delta", text: w + " " }); await sleep(18); }
          emit({ type: "text", text: message });
        };
        emit({ type: "conversation", conversation_id: body.conversation_id || "demo-conversation" });
        const names = allViews(d);
        const named = names.find((n) => text.includes(n.toLowerCase()));
        const sel = live(d).filter((e) => d.selection.includes(e.element_id));
        const selText = sel.map((e) => "#" + e.element_id + " (" + e.name + ", " + e.level + ")").join(" and ") || "nothing";
        try {
          const V = ensureVis(d);
          const catMatch = text.match(/\b(hide|show|turn (?:off|on))\s+(?:the\s+)?([a-z][a-z \/&-]{2,40}?)(?:\s+(?:category|categories|in this view|in the view))?\s*[.!?]?$/);
          const catRow = catMatch && V.categories.find((c) => c.name.toLowerCase().replace(/s$/, "") === catMatch[2].trim().replace(/s$/, ""));
          const wsTarget = /workset/.test(text) && V.worksets.find((w) => text.includes(w.name.toLowerCase()) || text.includes(w.name.toLowerCase().split(" - ").pop()));
          if (catRow) {
            const visible = catMatch[1] === "show" || catMatch[1] === "turn on";
            const hidden = new Set(V.hiddenCats[d.active_view] || []); visible ? hidden.delete(catRow.category_id) : hidden.add(catRow.category_id); V.hiddenCats[d.active_view] = [...hidden];
            await tool("set_category_visibility", { category_ids: [catRow.category_id], visible, view_name: d.active_view }, (visible ? "Showed" : "Hid") + " 1 category in '" + d.active_view + "'");
            await tool("get_revit_view", { view_name: d.active_view }, "", d.view_files[d.active_view]);
            await say((visible ? "Showed " : "Hid ") + catRow.name + " in " + d.active_view + ". Here is the view now; the Visibility button on the Home screen lists every category.");
          } else if (/\b(close|open)\s+(?:the\s+)?(?:\S.*?\s+)?workset/.test(text)) {
            const closing = /\bclose\s/.test(text);
            if (!wsTarget) { await tool("get_worksets", {}, JSON.stringify({ worksets: V.worksets.map((w) => w.name) })); await say("Which workset? The model has " + V.worksets.map((w) => w.name).join(", ") + "."); }
            else if (closing && wsTarget.is_active) { await tool("set_worksets_open", { workset_ids: [wsTarget.workset_id], open: false }, JSON.stringify({ error: "The active workset '" + wsTarget.name + "' cannot be closed. Make another workset active first." })); await say("Revit would not do that: the active workset '" + wsTarget.name + "' cannot be closed. Make another workset active first (Visibility > Worksets)."); }
            else { wsTarget.is_open = !closing; await tool("set_worksets_open", { workset_ids: [wsTarget.workset_id], open: !closing }, (closing ? "Closed" : "Opened") + " 1 workset(s)"); await say((closing ? "Closed the " : "Opened the ") + wsTarget.name + " workset. Elements on it " + (closing ? "are hidden" : "show again") + " in every view now."); }
          } else if (/workset/.test(text)) {
            await tool("get_worksets", { view_name: d.active_view }, JSON.stringify({ worksets: V.worksets.map((w) => ({ name: w.name, is_open: w.is_open })) }));
            await say("Open worksets: " + V.worksets.filter((w) => w.is_open).map((w) => w.name).join(", ") + ". Closed: " + (V.worksets.filter((w) => !w.is_open).map((w) => w.name).join(", ") || "none") + ". Ask me to open or close one, or use Visibility on the Home screen.");
          } else if (/filter/.test(text)) {
            const names = (V.viewFilters[d.active_view] || []).map((e) => V.filters.find((f) => f.filter_id === e.filter_id).name);
            await tool("get_view_filters", { view_name: d.active_view }, JSON.stringify({ filters: names }));
            await say(d.active_view + " has " + names.length + " filter(s): " + (names.join(", ") || "none") + ". Use Visibility > Filters to enable, hide, add or remove them.");
          } else if (/\blinks?\b/.test(text)) {
            await tool("get_revit_links", { view_name: d.active_view }, JSON.stringify({ links: V.links.map((l) => l.name) }));
            await say("Links: " + V.links.map((l) => l.name + " (" + (l.loaded ? "loaded" : "unloaded") + ")").join("; ") + ".");
          } else if (named && !/select|delete|comment|set /.test(text)) {
            await tool("activate_view", { view_name: named }, "Activated view '" + named + "'");
            d.active_view = named;
            await tool("get_revit_view", { view_name: named }, "", d.view_files[named]);
            await say("Here is " + named + ". It is now the active view in Revit; tap the image to zoom.");
          } else if (/select/.test(text) && !/comment/.test(text)) {
            if (/door/.test(text)) {
              const doors = live(d).filter((e) => e.category === "Doors").map((e) => e.element_id);
              d.selection = doors;
              await tool("select_elements", { element_ids: doors, show: true }, "Selected " + doors.length + " element(s)");
              await say("Selected all " + doors.length + " doors in Revit and zoomed to them. The Elements tab (Selected in Revit) lists them.");
            } else {
              await tool("get_selected_elements", {}, JSON.stringify({ count: sel.length, elements: sel.map((e) => ({ element_id: e.element_id, name: e.name, category: e.category })) }, null, 1));
              await say(sel.length ? "Selected in Revit right now: " + selText + ". Want me to change anything on them?" : "Nothing is selected in Revit. Pick elements on the Elements tab, or tell me a category to select.");
            }
          } else if (/comment|set /.test(text)) {
            const m = text.match(/to\s+"([^"]+)"|to\s+'([^']+)'|to\s+(\S+)/);
            const value = m ? (m[1] || m[2] || m[3]) : "Reviewed";
            const ids = sel.map((e) => e.element_id);
            await tool("get_selected_elements", {}, JSON.stringify({ count: sel.length }));
            if (!ids.length) { await say("Nothing is selected, so there is nothing to change. Select some elements first."); }
            else {
              ids.forEach((id) => { const p = findEl(d, id).info.parameters.find((x) => x.name === "Comments"); if (p) p.value = value; });
              await tool("set_element_parameter", { element_ids: ids, parameter_name: "Comments", value }, "Updated 'Comments' on " + ids.length + " of " + ids.length + " element(s)");
              await say("Done. Comments is now \"" + value + "\" on " + selText + ".");
            }
          } else if (/warning|health|problem/.test(text)) {
            await tool("get_revit_model_info", {}, JSON.stringify(d.model_info.warnings || d.model_info, null, 1));
            await say("The model has 7 warnings, 1 of them an error, and 1 unplaced room. The Home tab lists them under Model health.");
          } else if (/door/.test(text)) {
            const doors = live(d).filter((e) => e.category === "Doors");
            await tool("get_current_view_elements", { limit: 500, include_levels: true }, JSON.stringify({ total_elements: live(d).length, doors: doors.length }));
            await say("There are " + doors.length + " doors in the model: " + doors.map((e) => e.name).filter((v, i, a) => a.indexOf(v) === i).join(", ") + ". Say \"select the doors\" to select them in Revit.");
          } else if (/delete|remove/.test(text)) {
            await say("I can delete elements, but I confirm first. Tell me which element ids (or open one on the Elements tab and use Delete there).");
          } else if (/level|views?\b|sheet|section/.test(text)) {
            await tool("list_revit_views", {}, JSON.stringify(d.views.views_by_type, null, 1));
            await say("The model has " + names.length + " exportable views, including " + d.views.views_by_type.floor_plans.length + " floor plans. Name one, for example \"show me Level 2\" or \"open Section A-A\".");
          } else {
            await tool("get_current_view_info", {}, JSON.stringify(viewInfo(d), null, 1));
            await tool("get_revit_view", { view_name: d.active_view }, "", d.view_files[d.active_view]);
            await say("Here is the active view, " + d.active_view + ". Tap the image to zoom, or ask me to show another view, select the doors, or set Comments on the selection.");
          }
        } catch (e) { emit({ type: "error", message: String(e) }); }
        emit({ type: "done" });
        controller.close();
      },
    });
    return new Response(stream, { status: 200, headers: { "Content-Type": "application/x-ndjson" } });
  }

  // ---- router ---------------------------------------------------------------------------
  // ---- visibility state (worksets, filters, links, categories), shared by the API shim and the scripted assistant
  function ensureVis(d) {
    if (d.vis) return d.vis;

    const model = ["Air Terminals", "Casework", "Ceilings", "Columns", "Curtain Panels", "Doors", "Ducts", "Electrical Fixtures", "Floors", "Furniture", "Generic Models", "Lighting Fixtures", "Mechanical Equipment", "Pipes", "Planting", "Plumbing Fixtures", "Railings", "Roofs", "Rooms", "RVT Links", "Site", "Stairs", "Structural Columns", "Structural Framing", "Topography", "Walls", "Windows"];
    const anno = ["Area Tags", "Callouts", "Dimensions", "Door Tags", "Elevations", "Generic Annotations", "Grids", "Levels", "Lines", "Reference Planes", "Revision Clouds", "Room Tags", "Scope Boxes", "Sections", "Text Notes", "Wall Tags", "Window Tags"];
    d.vis = {
      worksets: [
        { workset_id: 0, name: "Architecture", is_open: true, is_editable: true, owner: "bminick", is_active: true, visible_by_default: true },
        { workset_id: 1, name: "Shared Levels and Grids", is_open: true, is_editable: false, owner: "jlee", is_active: false, visible_by_default: true },
        { workset_id: 2, name: "Structure", is_open: true, is_editable: false, owner: null, is_active: false, visible_by_default: true },
        { workset_id: 3, name: "MEP - Mechanical", is_open: false, is_editable: false, owner: null, is_active: false, visible_by_default: true },
        { workset_id: 4, name: "Site & Landscape", is_open: true, is_editable: false, owner: "mkhan", is_active: false, visible_by_default: false },
        { workset_id: 5, name: "Furniture & Equipment", is_open: true, is_editable: true, owner: null, is_active: false, visible_by_default: true }],
      wsVis: {},
      filters: [
        { filter_id: 9001, name: "Fire Rated Walls", kind: "rule", line_color: "#D32F2F", fill_color: "#FFCDD2" },
        { filter_id: 9002, name: "Existing Phase", kind: "rule", line_color: null, fill_color: null, halftone: true },
        { filter_id: 9003, name: "Mechanical Ducts", kind: "rule", line_color: "#1E88E5", fill_color: null },
        { filter_id: 9004, name: "Plumbing Fixtures", kind: "rule", line_color: "#43A047", fill_color: null },
        { filter_id: 9005, name: "Clash Set 2024-11", kind: "selection", line_color: "#FB8C00", fill_color: "#FFE0B2" },
        { filter_id: 9006, name: "Demolished", kind: "rule", line_color: "#757575", fill_color: null, halftone: true }],
      viewFilters: { "Level 1": [{ filter_id: 9001, enabled: true, visible: true }, { filter_id: 9002, enabled: true, visible: false }, { filter_id: 9005, enabled: false, visible: true }], "Level 2": [{ filter_id: 9001, enabled: true, visible: true }], "Level 1 RCP": [{ filter_id: 9003, enabled: true, visible: true }] },
      templated: ["Level 1 - Furniture"],
      links: [
        { link_id: 8101, type_id: 8001, name: "CLT101-STR.rvt", instance_name: "CLT101-STR.rvt : 1", loaded: true, status: "Loaded", nested: false, path: "BIM 360://CLT101/CLT101-STR.rvt" },
        { link_id: 8102, type_id: 8002, name: "CLT101-MEP.rvt", instance_name: "CLT101-MEP.rvt : 1", loaded: true, status: "Loaded", nested: false, path: "BIM 360://CLT101/CLT101-MEP.rvt" },
        { link_id: 8103, type_id: 8003, name: "SITE-SURVEY.rvt", instance_name: "SITE-SURVEY.rvt : 1", loaded: false, status: "Unloaded", nested: false, path: "C:\\Projects\\CLT101\\Links\\SITE-SURVEY.rvt" }],
      hiddenLinks: {},
      categories: model.map((n, i) => ({ category_id: -2000001 - i, name: n, kind: "model" })).concat(anno.map((n, i) => ({ category_id: -2000101 - i, name: n, kind: "annotation" }))),
      hiddenCats: { "Level 1": [-2000001 - model.indexOf("Topography"), -2000101 - anno.indexOf("Reference Planes")] },
    };
    return d.vis;
  }

  async function handle(method, path, query, body) {
    const d = await load();
    await sleep(120 + Math.random() * 180); // a little network latency
    if (path === "/api/status") return json(Object.assign({}, { connected: true, active_port: 48884, instances: [{ port: 48884, status: "active", document: d.document.document_title, revit_version: d.status.revit_version, is_active: true }] }, { document_title: d.document.document_title, revit_version: d.status.revit_version, health: "healthy", assistant: { available: true, model: "demo (scripted, in-browser)", effort: "n/a", reason: null, demo: true } }));
    if (path === "/api/instances/select") return json({ status: "active", port: body.port, message: "ok" });
    if (path === "/api/model") {
      const mi = JSON.parse(JSON.stringify(d.model_info));
      const counts = {}; live(d).forEach((e) => { counts[e.category] = (counts[e.category] || 0) + 1; });
      mi.element_summary = { total_elements: live(d).length, by_category: counts };
      mi.project_info.file_name = d.document.document_title;
      return json(mi);
    }
    if (path === "/api/levels") return json(d.levels);
    if (path === "/api/views") return json(d.views);
    if (path === "/api/views/current") return json({ status: "success", view_info: viewInfo(d) });
    if (path === "/api/views/current/elements") {
      const limit = Number(body.limit || 5000);
      const counts = {}; live(d).forEach((e) => { counts[e.category] = (counts[e.category] || 0) + 1; });
      const els = live(d).slice(0, limit).map((e) => ({ element_id: e.element_id, name: e.name, category: e.category, category_id: e.category_id, level: e.level, level_id: e.level_id }));
      return json({ status: "success", view_name: d.active_view, view_id: viewInfo(d).view_id, total_elements: live(d).length, returned_elements: els.length, limit, truncated: els.length < live(d).length, elements: els, category_counts: counts });
    }
    if (path === "/api/views/image") {
      const name = query.get("name");
      if (!d.view_files[name]) return revitError("View '" + name + "' not found", { error: "View not found" }, 502);
      if (/Schedule/.test(name)) return revitError("Revit cannot export '" + name + "' as an image: schedules have no graphics. Open it on a sheet instead.", { error: "export failed" }, 502);
      const r = await fetch(d.view_files[name]);
      return new Response(await r.arrayBuffer(), { status: 200, headers: { "Content-Type": "image/png", "Cache-Control": "no-store" } });
    }
    if (path === "/api/views/activate") {
      const name = body.view_name || allViews(d)[Number(body.view_id) - 7001];
      if (!allViews(d).includes(name)) return revitError("View not found", { error: "View not found" }, 502);
      d.active_view = name;
      return json({ status: "success", message: "Activated view '" + name + "'", view_name: name });
    }
    const V = ensureVis(d);
    const visView = () => { const n = (query && query.get("view_name")) || body.view_name || d.active_view; return allViews(d).includes(n) ? n : null; };
    const worksetsOut = (vn) => V.worksets.map((w) => { const setting = V.wsVis[vn + "|" + w.workset_id] || "default"; return Object.assign({}, w, { view_visibility: setting, visible_in_view: w.is_open && (setting === "visible" || (setting === "default" && w.visible_by_default)) }); });
    const filtersOut = (vn) => { const applied = (V.viewFilters[vn] || []).map((e) => Object.assign({}, V.filters.find((f) => f.filter_id === e.filter_id), e)); const ids = applied.map((a) => a.filter_id); return { status: "success", view_name: vn, view_id: 7001, filters: applied, available_filters: V.filters.filter((f) => !ids.includes(f.filter_id)).map((f) => ({ filter_id: f.filter_id, name: f.name, kind: f.kind })), locked_by_template: V.templated.includes(vn), overrides_allowed: !/Schedule/.test(vn) }; };
    const linksOut = (vn) => V.links.map((l) => Object.assign({}, l, { hidden_in_view: (V.hiddenLinks[vn] || []).includes(l.link_id), visible_in_view: l.loaded && !(V.hiddenLinks[vn] || []).includes(l.link_id) }));
    const catsOut = (vn) => { const hidden = V.hiddenCats[vn] || []; const rows = V.categories.map((c) => Object.assign({}, c, { hidden: hidden.includes(c.category_id) })); const locked = V.templated.includes(vn); return { status: "success", view_name: vn, view_id: 7001, model: rows.filter((c) => c.kind === "model"), annotation: rows.filter((c) => c.kind === "annotation"), analytical: [], locked_by_template: { model: locked, annotation: locked, analytical: locked } }; };
    const templLock = (vn, what) => revitError(what + " in '" + vn + "' are controlled by its view template. Edit the template or detach it first.", { error: "template" }, 502);
    if (path.startsWith("/api/worksets") || path.startsWith("/api/view/filters") || path.startsWith("/api/links") || path.startsWith("/api/view/categories")) {
      const vn = visView();
      if (!vn) return revitError("View not found", { error: "View not found" }, 502);
      if (path === "/api/worksets") return json({ status: "success", workshared: true, worksets: worksetsOut(vn), count: V.worksets.length, view_name: vn, view_id: 7001, locked_by_template: V.templated.includes(vn) });
      if (path === "/api/worksets/open") {
        const ids = (body.workset_ids || []).map(Number); const open = body.open !== false;
        for (const w of V.worksets) if (ids.includes(w.workset_id)) { if (!open && w.is_active) return revitError("The active workset '" + w.name + "' cannot be closed. Make another workset active first.", { error: "active" }, 502); w.is_open = open; }
        return json({ status: "success", message: (open ? "Opened " : "Closed ") + ids.length + " workset(s)", open, worksets: worksetsOut(vn) });
      }
      if (path === "/api/worksets/visibility") {
        if (V.templated.includes(vn)) return templLock(vn, "Workset visibility");
        for (const id of (body.workset_ids || []).map(Number)) V.wsVis[vn + "|" + id] = body.visibility;
        return json({ status: "success", message: "Set " + (body.workset_ids || []).length + " workset(s) to " + body.visibility + " in '" + vn + "'", visibility: body.visibility, worksets: worksetsOut(vn) });
      }
      if (path === "/api/worksets/active") {
        const t = V.worksets.find((w) => w.workset_id === Number(body.workset_id));
        if (!t || !t.is_open) return revitError("Only an open workset can be made active", { error: "closed" }, 502);
        V.worksets.forEach((w) => { w.is_active = w === t; });
        return json({ status: "success", message: "Active workset is now '" + t.name + "'", workset_id: t.workset_id });
      }
      if (path === "/api/view/filters") return json(filtersOut(vn));
      if (path.startsWith("/api/view/filters/")) {
        if (V.templated.includes(vn)) return templLock(vn, "Filters");
        const fid = Number(body.filter_id); const f = V.filters.find((x) => x.filter_id === fid);
        if (!f) return revitError("Filter not found", { error: "404" }, 502);
        const applied = V.viewFilters[vn] = V.viewFilters[vn] || [];
        let entry = applied.find((a) => a.filter_id === fid); let message;
        if (path.endsWith("/remove")) { if (entry) applied.splice(applied.indexOf(entry), 1); message = "Removed filter '" + f.name + "'"; }
        else {
          if (!entry) { entry = { filter_id: fid, enabled: true, visible: true }; applied.push(entry); }
          if (path.endsWith("/add")) message = "Added filter '" + f.name + "'";
          else { const ch = []; if (body.enabled != null) { entry.enabled = !!body.enabled; ch.push(entry.enabled ? "enabled" : "disabled"); } if (body.visible != null) { entry.visible = !!body.visible; ch.push(entry.visible ? "visible" : "hidden"); } message = "Filter '" + f.name + "' " + (ch.join(" and ") || "unchanged"); }
        }
        return json(Object.assign(filtersOut(vn), { message }));
      }
      if (path === "/api/links") return json({ status: "success", links: linksOut(vn), count: V.links.length, view_name: vn, view_id: 7001, links_category_hidden: false, locked_by_template: V.templated.includes(vn) });
      if (path === "/api/links/load") {
        const ids = (body.link_ids || []).map(Number); const load = body.load !== false; const done = [];
        for (const l of V.links) if (ids.includes(l.link_id) || ids.includes(l.type_id)) { l.loaded = load; l.status = load ? "Loaded" : "Unloaded"; done.push({ link_id: l.link_id, name: l.name, result: l.status }); }
        return json({ status: "success", message: (load ? "Loaded " : "Unloaded ") + done.length + " link(s)", load, results: done, errors: [], links: linksOut(vn) });
      }
      if (path === "/api/links/visibility") {
        if (V.templated.includes(vn)) return templLock(vn, "Link visibility");
        const ids = (body.link_ids || []).map(Number); const hidden = new Set(V.hiddenLinks[vn] || []);
        ids.forEach((id) => body.visible === false ? hidden.add(id) : hidden.delete(id)); V.hiddenLinks[vn] = [...hidden];
        return json({ status: "success", message: (body.visible === false ? "Hid " : "Showed ") + ids.length + " link(s) in '" + vn + "'", visible: body.visible !== false, links: linksOut(vn) });
      }
      if (path === "/api/view/categories") return json(catsOut(vn));
      if (path === "/api/view/categories/visibility") {
        if (V.templated.includes(vn)) return templLock(vn, "Model categories");
        const ids = (body.category_ids || []).map(Number); const hidden = new Set(V.hiddenCats[vn] || []);
        ids.forEach((id) => body.visible === false ? hidden.add(id) : hidden.delete(id)); V.hiddenCats[vn] = [...hidden];
        return json(Object.assign(catsOut(vn), { message: (body.visible === false ? "Hid " : "Showed ") + ids.length + (ids.length === 1 ? " category" : " categories") + " in '" + vn + "'", errors: [] }));
      }
    }
    if (path === "/api/selection" && method === "GET") {
      const els = live(d).filter((e) => d.selection.includes(e.element_id)).map((e) => ({ element_id: e.element_id, name: e.name, category: e.category, type_name: e.type_name, level: e.level }));
      return json({ status: "success", count: els.length, elements: els });
    }
    if (path === "/api/selection") { d.selection = (body.element_ids || []).map(Number); return json({ status: "success", message: "Selected " + d.selection.length + " element(s)", selected_count: d.selection.length }); }
    if (path === "/api/elements/parameter") {
      const ids = (body.element_ids || []).map(Number).filter((n) => !Number.isNaN(n));
      if (!ids.length || !body.parameter_name) return json({ error: "element_ids and parameter_name are required" }, 400);
      const results = ids.map((id) => {
        const e = findEl(d, id);
        if (!e) return { element_id: id, success: false, error: "Element not found" };
        const p = e.info.parameters.find((x) => x.name === body.parameter_name);
        if (!p) return { element_id: id, success: false, error: "Parameter '" + body.parameter_name + "' not found on element" };
        if (p.is_read_only) return { element_id: id, success: false, error: "Parameter '" + p.name + "' is read-only" };
        let v = body.value;
        if (p.storage_type === "Integer" && (p.value === "Yes" || p.value === "No")) v = Number(v) ? "Yes" : "No";
        if (p.storage_type === "Double" && v !== "" && !/^[\d\s.'"\-\/a-z]+$/i.test(String(v))) return { element_id: id, success: false, error: "'" + v + "' is not a valid length" };
        p.value = v; return { element_id: id, success: true, new_value: v };
      });
      const ok = results.filter((r) => r.success).length;
      const payload = { status: ok ? "success" : "error", parameter_name: body.parameter_name, message: "Updated '" + body.parameter_name + "' on " + ok + " of " + results.length + " element(s)", results };
      return ok ? json(payload) : revitError(results[0].error || payload.message, payload, 502);
    }
    if (path === "/api/elements/delete") {
      const ids = (body.element_ids || []).map(Number);
      if (!ids.length) return json({ error: "element_ids is required" }, 400);
      let n = 0; d.elements.forEach((e) => { if (ids.includes(e.element_id) && !e.deleted) { e.deleted = true; n++; } });
      d.selection = d.selection.filter((i) => !ids.includes(i));
      return json({ status: "success", deleted_count: n, message: "Deleted " + n + " element(s) (including dependents)" });
    }
    const m = path.match(/^\/api\/elements\/(\d+)$/);
    if (m) { const e = findEl(d, m[1]); return e ? json(e.info) : revitError("Element not found", { error: "Element not found" }, 502); }
    if (path === "/api/document" && method === "GET") { rememberDoc(d); return json(d.document); }
    if (path === "/api/document/open") return openDocument(d, body);
    if (path === "/api/models/recent") return json({ models: d.recent });
    if (path === "/api/models/forget") { d.recent = d.recent.filter((x) => x.key !== body.key); return json({ models: d.recent }); }
    if (path === "/api/document/save") return json({ status: "success", message: "Document saved (demo)" });
    if (path === "/api/document/sync") return json({ status: "success", message: "Synchronized with central (demo): " + (body.comment || "Synced from Revit Remote") });
    if (path === "/api/code") {
      const code = String(body.code || "");
      if (/raise|error/i.test(code)) return revitError("Code execution failed", { error: "ValueError: boom", traceback: "Traceback (most recent call last):\n  File \"<string>\", line 1, in <module>\nValueError: boom" }, 502);
      const out = /print\(/.test(code) ? code.replace(/.*print\((.*)\).*/s, "$1").replace(/doc\.Title/g, JSON.stringify(d.document.document_title)).replace(/^['"]|['"]$/g, "") : "(no output)";
      return json({ status: "success", output: "Demo: code is not run inside Revit here.\n>>> " + code.split("\n")[0] + "\n" + out });
    }
    if (path === "/api/assistant") return json({ available: true, model: "demo (scripted, in-browser)", effort: "n/a", reason: null, demo: true });
    if (path === "/api/assistant/chat") return body.message && body.message.trim() ? chat(d, body) : json({ error: "message is required" }, 400);
    if (path === "/api/assistant/reset") return json({ status: "ok" });
    return json({ error: "Unknown endpoint " + path }, 404);
  }

  const realFetch = window.fetch.bind(window);
  window.fetch = function (input, init) {
    const url = typeof input === "string" ? input : input.url;
    const u = new URL(url, location.href);
    const idx = u.pathname.indexOf("/api/");
    if (idx < 0) return realFetch(input, init);
    const path = u.pathname.slice(idx);
    const method = ((init && init.method) || "GET").toUpperCase();
    let body = {};
    try { if (init && init.body) body = JSON.parse(init.body); } catch (e) { body = {}; }
    const headers = new Headers((init && init.headers) || {});
    const token = (headers.get("Authorization") || "").replace(/^Bearer\s+/i, "") || u.searchParams.get("token");
    if (!token) return Promise.resolve(json({ error: "Unauthorized" }, 401));
    return handle(method, path, u.searchParams, body).catch((e) => json({ error: String(e) }, 500));
  };
})();
