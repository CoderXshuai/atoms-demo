"""Vercel ASGI entry point for the control plane."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app.main import app as app  # noqa: E402
