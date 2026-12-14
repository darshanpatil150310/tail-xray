"""Vercel entrypoint: Vercel's FastAPI support serves the `app` found here for every path."""
from app.main import app  # noqa: F401
