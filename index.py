"""Vercel WSGI entrypoint for the PaisaTrack Flask application."""

from app import create_app


app = create_app()
