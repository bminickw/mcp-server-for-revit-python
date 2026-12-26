# -*- coding: utf-8 -*-
"""Recent-models store for Revit Remote.

Cloud worksharing models (BIM 360 / Autodesk Construction Cloud) are opened by
region + project GUID + model GUID, which nobody wants to type on a phone.
Whenever the app sees a document open in Revit it remembers how to reopen it,
so the phone can offer a one-tap "Open" list later.
"""

import json
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from .auth import DEFAULT_TOKEN_DIR

MAX_ENTRIES = 25


def entry_key(entry: Dict[str, Any]) -> Optional[str]:
    cloud = entry.get("cloud") or {}
    if cloud.get("project_guid") and cloud.get("model_guid"):
        return "cloud:{}:{}".format(cloud["project_guid"].lower(), cloud["model_guid"].lower())
    if entry.get("file_path"):
        return "file:{}".format(entry["file_path"].lower())
    return None


def entry_from_document_info(info: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Build a recent-model entry from the /document_info/ route payload."""
    if not isinstance(info, dict):
        return None
    cloud = info.get("cloud") or {}
    if info.get("is_cloud") and cloud.get("project_guid") and cloud.get("model_guid"):
        return {
            "kind": "cloud",
            "title": info.get("document_title") or "Cloud model",
            "cloud": {
                "region": cloud.get("region") or "US",
                "project_guid": cloud["project_guid"],
                "model_guid": cloud["model_guid"],
            },
        }
    path = info.get("central_path") if info.get("is_workshared") and info.get("central_path") else info.get("file_path")
    if path:
        return {
            "kind": "central" if info.get("is_workshared") else "file",
            "title": info.get("document_title") or Path(path).name,
            "file_path": path,
        }
    return None


class RecentModels:
    def __init__(self, path: Optional[Path] = None):
        self.path = Path(path) if path else DEFAULT_TOKEN_DIR / "recent_models.json"
        self._lock = threading.Lock()

    def _read(self) -> List[Dict[str, Any]]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except (OSError, ValueError):
            return []

    def _write(self, entries: List[Dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(entries, indent=2), encoding="utf-8")

    def list(self) -> List[Dict[str, Any]]:
        with self._lock:
            return self._read()

    def remember(self, entry: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
        key = entry_key(entry) if entry else None
        if not key:
            return self.list()
        with self._lock:
            entries = [e for e in self._read() if e.get("key") != key]
            stored = dict(entry)
            stored["key"] = key
            stored["last_opened"] = time.time()
            entries.insert(0, stored)
            entries = entries[:MAX_ENTRIES]
            self._write(entries)
            return entries

    def forget(self, key: str) -> List[Dict[str, Any]]:
        with self._lock:
            entries = [e for e in self._read() if e.get("key") != key]
            self._write(entries)
            return entries

    def open_payload(self, key: str) -> Optional[Dict[str, Any]]:
        """Translate a stored entry back into an /open_document/ payload."""
        for entry in self.list():
            if entry.get("key") == key:
                if entry.get("cloud"):
                    return {"cloud": entry["cloud"]}
                return {"file_path": entry.get("file_path")}
        return None
