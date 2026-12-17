"""Small session-backed CSRF protection for the JSON API."""

import secrets
from hmac import compare_digest

from flask import Flask, jsonify, request, session


def get_csrf_token() -> str:
    """Return the session's CSRF token, creating one when needed."""
    token = session.get("csrf_token")
    if not isinstance(token, str):
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def install_csrf_protection(app: Flask) -> None:
    """Require a session-bound token for every state-changing request."""

    @app.before_request
    def protect_state_changes():
        if request.method not in {"POST", "PUT", "PATCH", "DELETE"}:
            return None
        expected = session.get("csrf_token")
        supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf_token")
        if (
            not isinstance(expected, str)
            or not isinstance(supplied, str)
            or not compare_digest(expected, supplied)
        ):
            return jsonify(error="CSRF token missing or invalid. Refresh your session and try again."), 400
        return None
