"""Entry point for uvicorn: `uv run uvicorn kinshift.api.main:app --reload`."""

from kinshift.api.app import create_app

app = create_app()
