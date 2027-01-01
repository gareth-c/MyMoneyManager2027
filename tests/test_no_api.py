"""The app is web only: there is no REST API and no API key management."""

from pathlib import Path

from web import create_app


def test_there_are_no_api_routes():
    Path("config/config.yaml").write_text("authentication:\n  enabled: false\n", encoding="utf-8")
    app = create_app()

    assert not [rule.rule for rule in app.url_map.iter_rules() if "api" in rule.rule]
    assert "API" not in app.test_client().get("/settings").get_data(as_text=True)
    assert not Path("data/api_keys.csv").exists()
