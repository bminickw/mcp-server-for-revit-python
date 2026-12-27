# Spatial BIM Remote: the phone app

Spatial BIM Remote (the `revit_remote` package) lets you see and control Revit on your workstation from your phone.
It is a small web server (`remote.py`) that runs next to Revit and serves a
phone-sized web app you install on the home screen. It reuses the same
pyRevit Routes bridge and the same MCP tools as `main.py`, so anything Claude
can do through the MCP server, you (or Claude, from the phone) can do remotely.

```
Phone (installed web app)
   |  HTTPS/HTTP + pairing token  (Wi-Fi, Tailscale, VPN or tunnel)
   v
remote.py  (Starlette, port 8787, on the workstation)
   |  in-process              |  Claude API (optional, "Claude" tab)
   v                          v
main.py helpers + MCP tools   Claude Opus runs the same tools
   |  HTTP (localhost:48884)
   v
pyRevit Routes inside Revit
```

## What you get on the phone

| Tab | What it does |
|-----|--------------|
| **Home** | Connection status, open document, Revit version and instance switcher; active view; project info; warnings; element counts; levels; linked models. Quick actions: Refresh, Save, Sync with central, open the active view image. |
| **Views** | Every exportable view grouped by type, with search. Tap one for a full-screen image (pinch to zoom, double-tap), make it the active view in Revit, or hand it to Claude. |
| **Visibility** | From the Home quick action (active view) or the Visibility button in the viewer (that view). Five tabs: **Worksets** (open/close model-wide, make active, Show/Hide/Auto per view), **Filters** (enable, show/hide, add or remove view filters), **Links** (load/unload Revit links, show/hide per view), **Model** and **Annotation** categories (tick on/off, search, show/hide all matches). Views whose template controls a setting show a lock note and disable those controls. If Revit refuses part of a change (for example a category that cannot be hidden in that view), the toast says what was skipped. The open tab refreshes when you return to the app, so changes made at the workstation show up. |
| **Elements** | Elements in the active view or the current Revit selection, with category chips and search. Lists are capped at 800 rows; on bigger views (tested with 100,000 elements) the search box and chips query Revit directly, so any element stays reachable. Tap an element for its instance and type parameters; tap an instance parameter to edit it; select/zoom it in Revit; delete it (with confirmation); or ask Claude about it. |
| **Claude** | A chat with Claude that runs on your workstation with all the Revit MCP tools. It streams what it is doing (each tool call is shown as a chip you can expand) and sends back view images inline. This is the main way to make non-trivial changes from the phone. |
| **⚙ Settings** | IronPython console (runs code inside Revit), pairing token, forget-this-phone. |

Everything is designed for one-handed use: a bottom tab bar, 44 px+ tap targets,
bottom sheets instead of dialogs, and dark colours that work outdoors.

## Setup on the workstation

1. Install Revit, pyRevit and this extension as described in the main README,
   and turn on the pyRevit Routes server.
2. Install the optional dependencies (QR codes and the Claude assistant):

   ```bash
   uv sync --extra remote
   ```

3. Start the server:

   ```bash
   uv run remote.py
   ```

   It prints a pairing URL and a QR code, for example
   `http://192.168.1.20:8787/?token=…`. A token is generated on first run and
   stored in `~/.revit_remote/token`; set `REVIT_REMOTE_TOKEN` or pass
   `--token` to choose your own.
4. On the workstation, open <http://127.0.0.1:8787/pair> to get a large QR
   code (the page only works from the workstation itself).

### Pair the phone

1. Scan the QR code (or open the pairing link) on the phone. The token is
   stored on the phone; it is never shown in the URL again.
2. Install it as an app: **Share → Add to Home Screen** on iOS, or the
   **Install app** prompt on Android. It opens full screen with its own icon.

### Reaching the workstation when you are away

The phone needs a network path to the workstation. Pick one:

- **Tailscale (recommended).** Install Tailscale on both devices; the phone can
  then use the workstation's Tailscale IP from anywhere, encrypted, with no
  port forwarding. Start the server with that address so the pairing page
  shows it: `uv run remote.py --public-url http://100.x.y.z:8787`.
- **Your VPN.** Same idea with the office or home VPN.
- **A tunnel** (Cloudflare Tunnel, ngrok, …) pointed at port 8787. Use
  `--host 127.0.0.1` so only the tunnel can reach the server, and pass the
  public URL with `--public-url https://…`.
- **Same Wi-Fi only.** The default (`--host 0.0.0.0`) works on the LAN.

Do **not** port-forward 8787 straight from the internet. pyRevit Routes has no
authentication of its own; the pairing token is the only lock on the door, and
plain HTTP on the open internet would expose it.

### The Claude tab

The assistant uses the Claude API from the workstation. Sign in once there:

```bash
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```

Then restart `remote.py`. The default model is `claude-opus-5-6` at `medium`
effort; override with `REVIT_REMOTE_MODEL` and `REVIT_REMOTE_EFFORT`
(`low`/`medium`/`high`/`xhigh`/`max`). Server-side refusal fallbacks are turned on
(`fallbacks: "default"`) so a declined request is re-run on a fallback model
inside the same call. Claude Opus 5.6 requires 30-day data retention on your
Anthropic organization.

Conversations are kept in memory on the workstation (6 hours) and the phone
remembers which one it is in; tap **＋** for a fresh one.

Without credentials or the `anthropic` package the tab explains what is
missing and the rest of the app keeps working.

## Cloud worksharing models (BIM 360 / Autodesk Construction Cloud)

The phone never talks to Autodesk's cloud. Revit on the workstation does, with
the Autodesk account that is signed in there, and the phone talks to Revit. So:

- **A cloud model that is already open** works with no extra setup: browse it,
  edit it, and use **Sync** on the Home tab. Sync uses Revit's
  `SynchronizeWithCentral`, which for cloud models publishes to ACC exactly as
  the Sync button does; a Revit sign-in that has expired on the workstation
  will make it fail, and the error is shown on the phone.
- **Opening a cloud model remotely** uses its *region*, *project GUID* and
  *model GUID* (Revit's `ModelPathUtils.ConvertCloudGUIDsToCloudPath`). You
  do not need to type them: whenever the app sees a document open in Revit it
  stores how to reopen it in `~/.revit_remote/recent_models.json`, and the
  Home tab lists those models with an **Open** button. Open each cloud model
  once at your desk and it is one tap away from the phone afterwards.
- **File-based central models** (a `*_Central.rvt` on a server share) are
  opened the way Revit's Open dialog does it: through a local copy named
  `<Central>_<username>.rvt` in your Documents folder, created on first open
  and reused afterwards. Never directly, which would lock the central for
  everyone. Tick **Create a fresh local copy** (or pass `new_local`) to rename
  the old local and start clean.
- **Open another ›** on the Home tab also accepts GUIDs typed by hand (from
  an ACC model link, or from Claude: *"what are the GUIDs of this model?"*
  calls `get_document_info`), or a local/network/Revit Server path.
  Options: open with all worksets closed (fastest), detach from central, audit.
- The Claude tab can do the same through `open_document(project_guid=…, model_guid=…, region=…)`.

Requirements and limits:

- Revit must be running (use Claude's `launch_revit` tool or the console if it
  is not) and signed in to an Autodesk account with access to the project. The
  sign-in cannot be done from the phone.
- The running Revit version must match the cloud model's version.
- Revit shows its own dialogs for some situations (model upgrade prompts,
  missing links, "model not synchronized" warnings). pyRevit Routes cannot
  dismiss arbitrary dialogs, so a stuck open or sync is something to check at
  the workstation; Claude's `execute_revit_code` can handle known dialogs
  through `DialogBoxShowing` handlers if you need that routinely.
- Regions: `US` and `EMEA` are supported everywhere; `AUS` and `APAC` are
  passed through for Revit versions that know them.

## Try it without Revit

```bash
uv run remote.py --demo
```

Demo mode starts a fake pyRevit Routes server with a small sample model,
draws plan/section/3D images, and uses a scripted assistant (no API key) so
you can click through every screen. The scripted assistant understands a few
phrases, for example "show me Level 2", "select the doors", "hide topography",
"close the mechanical workset", "which worksets are open?" and "what filters
are on this view"; it drives the same MCP tools the real assistant uses.

## Options and environment

| Flag / variable | Default | Meaning |
|-----------------|---------|---------|
| `--host` / `REVIT_REMOTE_HOST` | `0.0.0.0` | Interface to listen on. |
| `--port` / `REVIT_REMOTE_PORT` | `8787` | Port for the phone app. |
| `--token` / `REVIT_REMOTE_TOKEN` | stored file | Pairing token. |
| `--public-url` | LAN addresses | Extra URL(s) to show on the pairing page. Repeatable. |
| `--demo` | off | Fake Revit and scripted assistant. |
| `--demo-elements N` | 62 | With `--demo`: pad the fake model out to N elements (e.g. `100000`) to stress-test the app. |
| `REVIT_HOST`, `REVIT_PORT`, `REVIT_PORT_SCAN_*` | see README | Same Revit connection settings as `main.py`. |
| `REVIT_REMOTE_MODEL`, `REVIT_REMOTE_EFFORT` | `claude-opus-5-6`, `medium` | Assistant model and effort. |
| `REVIT_REMOTE_MAX_TOOL_ROUNDS` | `25` | Safety cap on tool calls per message. |

## API

All routes under `/api/` need `Authorization: Bearer <token>` (or `?token=`).

| Method & path | Purpose |
|---------------|---------|
| `GET /api/status` | Revit connection, instances, assistant availability |
| `POST /api/instances/select` `{port}` | Pin a Revit instance |
| `GET /api/model`, `GET /api/levels` | Model summary, levels |
| `GET /api/views`, `GET /api/views/current` | View lists, active view |
| `GET /api/views/image?name=` | PNG export of a view |
| `POST /api/views/activate` `{view_name|view_id}` | Switch active view |
| `POST /api/views/current/elements` | Elements in the active view |
| `GET/POST /api/selection` | Read / set the Revit selection |
| `GET /api/elements/{id}` | Element summary and parameters |
| `POST /api/elements/parameter` `{element_ids, parameter_name, value}` | Set an instance parameter |
| `POST /api/elements/delete` `{element_ids}` | Delete elements |
| `GET /api/document` | Active document: title, cloud GUIDs or central path, workshared/detached flags |
| `POST /api/document/open` `{file_path | cloud{region,project_guid,model_guid} | key, detach, audit, close_worksets, new_local}` | Open a file or cloud model |
| `GET /api/models/recent`, `POST /api/models/forget` `{key}` | Recently opened models |
| `POST /api/document/save`, `POST /api/document/sync` | Save / synchronize |
| `POST /api/code` `{code}` | Run IronPython inside Revit |
| `POST /api/assistant/chat` `{message, conversation_id}` | Streams NDJSON events |
| `POST /api/assistant/reset` | Forget a conversation |

## New Revit routes and MCP tools

This feature added routes in `revit_mcp/elements.py` and `revit_mcp/views.py`,
and matching MCP tools in `tools/element_tools.py`, which Claude Desktop and the
phone assistant both get:

`get_selected_elements`, `select_elements`, `get_element_info`,
`set_element_parameter`, `delete_elements`, `activate_view`, `get_document_info`;
and `open_document` now opens cloud models by GUID.

## Branding

The app carries the Spatial BIM identity: navy surfaces, vellum text, blue accents and the
isometric logo mark, with Big Shoulders Display for headings, Inter for body copy and IBM Plex
Mono for labels and data. Fonts are self-hosted under `revit_remote/static/fonts/` so the app
renders the same on a phone with no internet access. Colours live as CSS variables at the top of
`revit_remote/static/styles.css`; the logo and home-screen icons are in `revit_remote/static/brand/`
and `revit_remote/static/icon-*.png`.
