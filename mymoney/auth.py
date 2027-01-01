"""Authentication utilities for MyMoneyManager."""

from pathlib import Path
from typing import Optional

import yaml
from werkzeug.security import check_password_hash, generate_password_hash

from mymoney.atomic_file import write_atomic


def get_config_path() -> Path:
    """Get path to config file."""
    return Path("config/config.yaml")


def load_auth_config() -> dict:
    """Load authentication config from config.yaml."""
    config_path = get_config_path()
    if not config_path.exists():
        return {}

    with open(config_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f) or {}

    return config.get("authentication", {})


def get_password_hash() -> Optional[str]:
    """Get stored password hash from config, or None if not configured."""
    auth_config = load_auth_config()
    return auth_config.get("password_hash")


def verify_password(password: str) -> bool:
    """Verify password against stored hash. Returns True if valid."""
    password_hash = get_password_hash()
    if not password_hash:
        return False
    return check_password_hash(password_hash, password)


def is_auth_enabled() -> bool:
    """Check if authentication is enabled in config."""
    auth_config = load_auth_config()
    return auth_config.get("enabled", True)


def is_auth_configured() -> bool:
    """Check if authentication is both enabled and has a password configured."""
    if not is_auth_enabled():
        return True  # Auth disabled, so no setup needed

    password_hash = get_password_hash()
    return password_hash is not None and len(password_hash) > 0


def generate_hash(password: str) -> str:
    """Generate a password hash suitable for storing in config.

    Use this to create a hash for a new password:
        >>> from mymoney.auth import generate_hash
        >>> hash_val = generate_hash("my-secure-password")
        >>> print(hash_val)
        pbkdf2:sha256:600000$...
    """
    return generate_password_hash(password, method="pbkdf2:sha256")


def save_password_hash(password_hash: str) -> bool:
    """Save password hash to config.yaml.

    Returns True on success, False on failure.
    """
    try:
        config_path = get_config_path()
        config_path.parent.mkdir(parents=True, exist_ok=True)

        # Load existing config
        if config_path.exists():
            with open(config_path, "r", encoding="utf-8") as f:
                config = yaml.safe_load(f) or {}
        else:
            config = {}

        # Update auth config
        if "authentication" not in config:
            config["authentication"] = {}

        config["authentication"]["password_hash"] = password_hash

        # Save config
        text = yaml.dump(config, default_flow_style=False, sort_keys=False)
        write_atomic(config_path, text.encode("utf-8"))

        return True
    except (IOError, OSError):
        return False
