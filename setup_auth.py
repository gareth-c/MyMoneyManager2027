#!/usr/bin/env python3
"""Setup authentication password in config.yaml.

Usage:
    python3 setup_auth.py

This script will prompt you to enter a password, generate a secure hash,
and update config/config.yaml with the authentication settings.
"""

import getpass
from pathlib import Path

import yaml

from mymoney.atomic_file import write_atomic
from mymoney.auth import generate_hash


def main() -> None:
    """Prompt user for password and update config."""
    config_path = Path("config/config.yaml")

    # Load existing config
    if config_path.exists():
        with open(config_path, "r", encoding="utf-8") as f:
            config = yaml.safe_load(f) or {}
    else:
        config = {}

    print("=" * 60)
    print("MyMoneyManager — Authentication Setup")
    print("=" * 60)
    print()

    # Prompt for password
    password = getpass.getpass("Enter password: ")
    password_confirm = getpass.getpass("Confirm password: ")

    if password != password_confirm:
        print("❌ Passwords do not match")
        return

    if not password:
        print("❌ Password cannot be empty")
        return

    if len(password) < 8:
        print("⚠️  Warning: password is shorter than 8 characters")

    # Generate hash
    print()
    print("Generating password hash...")
    password_hash = generate_hash(password)

    # Update config
    if "authentication" not in config:
        config["authentication"] = {}

    config["authentication"]["enabled"] = True
    config["authentication"]["password_hash"] = password_hash

    # Save config
    text = yaml.dump(config, default_flow_style=False, sort_keys=False)
    write_atomic(config_path, text.encode("utf-8"))

    print("✓ Configuration saved to config/config.yaml")
    print()
    print("Authentication settings:")
    print("  enabled: True")
    print(f"  password_hash: {password_hash[:50]}...")
    print()
    print("Restart the Flask app to apply changes.")
    print()


if __name__ == "__main__":
    main()
