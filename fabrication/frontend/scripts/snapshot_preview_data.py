"""Capture the demo API into fabrication/frontend/src/api/preview-data.json."""
import json, sys, urllib.request

BASE = "http://127.0.0.1:8000/api/v1"
def call(path, method="GET", body=None, token=None):
    req = urllib.request.Request(BASE + path, method=method, data=json.dumps(body).encode() if body else None,
                                 headers={"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})})
    with urllib.request.urlopen(req) as r:
        return json.load(r)

tok = call("/auth/login/json", "POST", {"email": "admin@spatialbim.com", "password": "admin"})["access_token"]
g = lambda p: call(p, token=tok)
snap = {
    "users": g("/users"), "projects": g("/projects"), "packages": g("/packages"),
    "spools": g("/spools?limit=1000")["items"], "workflows": g("/workflows"), "workflowRules": g("/workflow-rules"),
    "materialTypes": g("/material-types"), "parameterMappings": g("/parameter-mappings"), "stations": g("/stations"),
    "shipments": g("/shipments"), "dashboard": g("/dashboard/summary"), "cutList": g("/cut-list?open_only=false"),
}
snap["boms"] = {k["id"]: g(f"/packages/{k['id']}/bom") for k in snap["packages"]}
snap["spoolDetails"] = {s["id"]: g(f"/spools/{s['id']}") for s in snap["spools"]}
out = sys.argv[1]
json.dump(snap, open(out, "w"), default=str)
print("snapshot:", {k: (len(v) if isinstance(v, (list, dict)) else 1) for k, v in snap.items()})
