# -*- coding: utf-8 -*-
"""Pairing-token authentication for Revit Remote.

pyRevit Routes has no authentication, so the remote server must never be
exposed without one. A single random token is generated on first run and
stored in the user's home directory; the phone keeps it after pairing.
"""

import hmac
import os
import secrets
from pathlib import Path
from typing import Optional

TOKEN_ENV = "REVIT_REMOTE_TOKEN"
DEFAULT_TOKEN_DIR = Path.home() / ".revit_remote"
TOKEN_FILE_NAME = "token"


def token_path(directory: Optional[Path] = None) -> Path:
    return (directory or DEFAULT_TOKEN_DIR) / TOKEN_FILE_NAME


def load_or_create_token(directory: Optional[Path] = None, explicit: Optional[str] = None) -> str:
    """Return the pairing token, creating and persisting one if needed.

    Precedence: explicit argument > REVIT_REMOTE_TOKEN env > stored file > new token.
    """
    if explicit:
        return explicit.strip()
    env_token = os.environ.get(TOKEN_ENV)
    if env_token:
        return env_token.strip()

    path = token_path(directory)
    if path.is_file():
        stored = path.read_text(encoding="utf-8").strip()
        if stored:
            return stored

    token = secrets.token_urlsafe(24)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(token, encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass  # Windows ignores POSIX modes
    return token


def token_matches(expected: str, candidate: Optional[str]) -> bool:
    """Constant-time token comparison."""
    if not candidate:
        return False
    return hmac.compare_digest(expected.encode("utf-8"), candidate.encode("utf-8"))


def extract_token(headers, query_params) -> Optional[str]:
    """Pull a token from an Authorization: Bearer header or ?token= query."""
    auth = headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return query_params.get("token")
