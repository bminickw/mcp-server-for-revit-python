"""Build a self-contained, browser-only copy of the Spatial BIM Remote demo for hosting."""
import base64, json, os, re, shutil, sys, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("REVIT_PORT", "1")  # keep main.py from scanning
from revit_remote.demo import STATE, VIEWS, LEVELS, start_demo_revit  # noqa: E402

OUT = ROOT / "hosted_demo"
STATIC = OUT / "static"
VIEWDIR = STATIC / "views"
for d in (STATIC, VIEWDIR):
    d.mkdir(parents=True, exist_ok=True)

port = start_demo_revit(port=0)  # fresh in-process backend on a free port
base = "http://127.0.0.1:{}/revit_mcp".format(port)

def get(path):
    with urllib.request.urlopen(base + path, timeout=30) as r:
        return json.loads(r.read().decode())

def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "view"

all_views = [n for group in VIEWS.values() for n in group]
view_files = {}
for name in all_views:
    img = get("/get_view/" + urllib.request.quote(name, safe=""))
    fn = slug(name) + ".png"
    (VIEWDIR / fn).write_bytes(base64.b64decode(img["image_data"]))
    view_files[name] = "static/views/" + fn

data = {
    "status": get("/status/"),
    "model_info": get("/model_info/"),
    "levels": get("/list_levels/"),
    "views": get("/list_views/"),
    "view_info": get("/current_view_info/")["view_info"],
    "document_info": get("/document_info/"),
    "view_files": view_files,
    "view_kinds": {n: ("3d" if n in VIEWS["3d_views"] else "section" if n in VIEWS["sections"] + VIEWS["elevations"] else "plan") for n in all_views},
    "elements": [dict(STATE.summary(e), category_id=e["category_id"], level_id=e["level_id"], info=STATE.info(e)) for e in STATE.elements],
    "selection": list(STATE.selection),
    "active_view": STATE.active_view,
}
(STATIC / "demo-data.json").write_text(json.dumps(data))
print("views:", len(view_files), "elements:", len(data["elements"]), "data bytes:", (STATIC / "demo-data.json").stat().st_size)

# static assets with relative paths
src = ROOT / "revit_remote" / "static"
for sub in ("brand", "fonts"):
    shutil.copytree(src / sub, STATIC / sub, dirs_exist_ok=True)
for f in ("styles.css", "app.js", "icon.svg", "icon-192.png", "icon-512.png"):
    shutil.copy(src / f, STATIC / f)
# font files sit next to the stylesheet in the hosted copy
css_path = STATIC / "styles.css"
css_path.write_text(css_path.read_text().replace('url("/static/', 'url("'))
html = (src / "index.html").read_text()
html = html.replace('href="/manifest.webmanifest"', 'href="manifest.webmanifest"')
html = html.replace('"/static/', '"static/')
html = html.replace("<title>", "<title>", 1)
search = ('<meta name="claude:search" content="Spatial BIM Remote demo: a phone-sized web app for seeing and controlling '
          'Autodesk Revit from a phone, running here against a built-in sample model with no Revit needed. '
          'Browse views as zoomable images, inspect elements and edit parameters, open models, save and sync, '
          'and chat with a scripted assistant that shows tool calls. Dark mobile dashboard, like a BIM viewer or remote control app.">')
html = re.sub(r"(<title>.*?</title>)", r"\1\n" + search, html, count=1)
html = html.replace('<script src="static/app.js"></script>', '<script src="static/demo-shim.js"></script>\n<script src="static/app.js"></script>')
# demo banner line under the pair screen is not needed: the shim auto-pairs.
(OUT / "index.html").write_text(html)
manifest = json.loads((src / "manifest.webmanifest").read_text())
manifest["start_url"] = "./"
manifest["scope"] = "./"
for icon in manifest.get("icons", []):
    icon["src"] = icon["src"].lstrip("/")
(OUT / "manifest.webmanifest").write_text(json.dumps(manifest, indent=2))
print("built", OUT)
