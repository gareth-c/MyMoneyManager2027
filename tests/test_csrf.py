"""Session forms need a CSRF token."""

import io
import re
from pathlib import Path

import pytest

from web import create_app

TEMPLATES = Path(__file__).parent.parent / "web" / "templates"
_POST_FORM = re.compile(r"""<form\b(?:[^>{]|\{\{.*?\}\}|\{%.*?%\})*?method=["']post["']"""
                        r"""(?:[^>{]|\{\{.*?\}\}|\{%.*?%\})*>""", re.IGNORECASE | re.DOTALL)


@pytest.fixture
def client():
    Path("config/config.yaml").write_text(
        "authentication:\n  enabled: false\n", encoding="utf-8")
    return create_app().test_client()


def _token(client):
    page = client.get("/settings").get_data(as_text=True)
    return re.search(r'name="csrf_token" value="([^"]+)"', page).group(1)


@pytest.mark.parametrize("url", [
    "/settings",
    "/settings/import",
    "/settings/backup/create",
    "/settings/backup/delete/backup_1.zip",
    "/settings/owners/Alex/delete",
    "/investments/delete/abc",
    "/login",
    "/setup",
    "/api/cash",
])
def test_post_without_token_is_refused(client, url):
    assert client.post(url, data={}).status_code == 400
    assert client.post(url, data={"csrf_token": "wrong"}).status_code == 400
    assert client.post(url, data={"csrf_token": "é"}).status_code == 400


def test_refused_requests_change_nothing(client):
    Path("data/backups").mkdir()
    backup = Path("data/backups/backup_1.zip")
    backup.write_bytes(b"x")
    before = Path("config/config.yaml").read_text(encoding="utf-8")

    client.post("/settings/backup/delete/backup_1.zip")
    client.post("/settings", data={"base_currency": "GBP"})
    client.post("/settings/import", data={"import_file": (io.BytesIO(b"x"), "a.zip")})

    assert backup.exists()
    assert Path("config/config.yaml").read_text(encoding="utf-8") == before


def test_post_with_token_works(client):
    Path("data/backups").mkdir()
    backup = Path("data/backups/backup_1.zip")
    backup.write_bytes(b"x")

    response = client.post("/settings/backup/delete/backup_1.zip",
                           data={"csrf_token": _token(client)})

    assert response.status_code == 302
    assert not backup.exists()


def test_another_sessions_token_is_refused(client):
    other = client.application.test_client()
    token = _token(other)
    _token(client)

    assert client.post("/settings", data={"csrf_token": token}).status_code == 400


def test_every_post_form_carries_the_token():
    found = 0
    for template in TEMPLATES.glob("*.html"):
        text = template.read_text(encoding="utf-8")
        for form in _POST_FORM.finditer(text):
            found += 1
            assert text[form.end():].lstrip().startswith("{{ csrf_field() }}"), (
                f"{template.name}: {form.group(0)}")
    assert found > 20


@pytest.mark.parametrize("url", [
    "/settings", "/investments/add", "/cash/add", "/properties/add", "/pensions/add",
    "/future-rsus/add", "/reports/partner-estate-report",
])
def test_form_pages_render_with_a_token(client, url):
    response = client.get(url)

    assert response.status_code == 200
    assert 'name="csrf_token"' in response.get_data(as_text=True)
