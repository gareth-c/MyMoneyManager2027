"""Every page names the icon, and the icon loads before signing in or migrating."""

from pathlib import Path

import pytest

from web import create_app

LINK = '<link rel="icon" href="/static/favicon.svg" type="image/svg+xml">'


@pytest.fixture
def client():
    Path("config/config.yaml").write_text("authentication:\n  enabled: true\n",
                                          encoding="utf-8")
    return create_app().test_client()


def test_the_icon_loads_without_signing_in(client):
    response = client.get("/static/favicon.svg")

    assert response.status_code == 200
    assert response.mimetype == "image/svg+xml"


def test_every_page_template_names_the_icon():
    templates = Path(__file__).resolve().parent.parent / "web" / "templates"
    for name in ("base", "login", "setup", "migrate"):
        text = (templates / f"{name}.html").read_text(encoding="utf-8")
        assert "url_for('static', filename='favicon.svg')" in text, name


def test_the_sign_in_side_shows_the_link(client):
    assert LINK in client.get("/setup").get_data(as_text=True)
