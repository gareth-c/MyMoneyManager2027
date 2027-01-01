"""Authentication routes for MyMoneyManager."""

from urllib.parse import urlparse

from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from mymoney.auth import (
    generate_hash,
    is_auth_configured,
    is_auth_enabled,
    save_password_hash,
    verify_password,
)

auth_bp = Blueprint("auth", __name__)


def _is_safe_redirect(target: str) -> bool:
    """Check if redirect target is safe (local path only).

    Prevents open redirect attacks by ensuring:
    - Target starts with /
    - Target doesn't start with // (which could be protocol-relative URL)
    - Target is a local path (no domain)
    """
    if not target:
        return False

    # Reject protocol-relative URLs
    if target.startswith("//"):
        return False

    # Parse and check it's a local path
    parsed = urlparse(target)

    # If there's a netloc (domain), it's not local
    if parsed.netloc:
        return False

    # Must start with /
    return target.startswith("/")


@auth_bp.route("/login", methods=["GET", "POST"])
def login() -> str:
    """Login page and password verification."""
    if request.method == "POST":
        password = request.form.get("password", "")

        # Verify using constant-time comparison
        if verify_password(password):
            session["authenticated"] = True
            session.permanent = True
            next_page = request.args.get("next", "/")

            # Validate next_page is safe
            if not _is_safe_redirect(next_page):
                next_page = "/"

            return redirect(next_page)

        flash("Invalid password", "error")

    return render_template("login.html", auth_enabled=is_auth_enabled())


@auth_bp.route("/setup", methods=["GET", "POST"])
def setup() -> str:
    """Setup initial password if authentication is enabled but not configured."""
    # Only allow access if auth is enabled but not yet configured
    if not is_auth_enabled() or is_auth_configured():
        return redirect(url_for("auth.login"))

    if request.method == "POST":
        password = request.form.get("password", "").strip()
        password_confirm = request.form.get("password_confirm", "").strip()

        # Validate
        if not password:
            flash("Password cannot be empty", "error")
            return render_template("setup.html")

        if len(password) < 8:
            flash("Password must be at least 8 characters", "error")
            return render_template("setup.html")

        if password != password_confirm:
            flash("Passwords do not match", "error")
            return render_template("setup.html")

        # Generate hash and save
        password_hash = generate_hash(password)
        if save_password_hash(password_hash):
            flash("Password configured successfully! Please log in.", "success")
            return redirect(url_for("auth.login"))

        flash("Failed to save password. Please try again.", "error")

    return render_template("setup.html")


@auth_bp.route("/logout")
def logout() -> str:
    """Clear session and logout user."""
    session.clear()
    flash("You have been logged out", "info")
    return redirect(url_for("auth.login"))
