"""Vercel Python Serverless Function entrypoint for /api/*."""
import sys
from pathlib import Path

ROOT = str(Path(__file__).resolve().parent.parent)
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from backend.database import DEFAULT_DB
from backend.server import APIHandler, ServerState

_state = ServerState(DEFAULT_DB, allow_same_host=True)


class handler(APIHandler):
    _ctx = _state
