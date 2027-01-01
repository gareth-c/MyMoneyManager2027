"""CSRF protection for the session-based pages.

Every form carries a token held in the session.
"""

import secrets

from flask import Flask, abort, request, session
from markupsafe import Markup

FIELD_NAME = "csrf_token"
_SAFE_METHODS = ("GET", "HEAD", "OPTIONS", "TRACE")


def _token() -> str:
    """Return this session's token, creating it on first use."""
    if FIELD_NAME not in session:
        session[FIELD_NAME] = secrets.token_urlsafe(32)
    return session[FIELD_NAME]


def csrf_field() -> Markup:
    """Return the hidden input that every POST form must include."""
    return Markup('<input type="hidden" name="{}" value="{}">').format(FIELD_NAME, _token())


def _check_token() -> None:
    """Refuse a state-changing request that lacks this session's token."""
    if request.method in _SAFE_METHODS:
        return
    expected = session.get(FIELD_NAME, "")
    sent = request.form.get(FIELD_NAME, "")
    if not expected or not secrets.compare_digest(sent.encode(), expected.encode()):
        abort(400, "This form has expired. Go back, reload the page and try again.")


def init_app(app: Flask) -> None:
    """Check the token on every request and make csrf_field() available to templates."""
    app.before_request(_check_token)
    app.jinja_env.globals.update(csrf_field=csrf_field)
