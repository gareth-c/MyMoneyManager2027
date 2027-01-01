"""The AI export review answers live in the database."""

import zipfile

from mymoney import data_archive
from mymoney.ai_export_profile import load_profile, save_profile


def test_nothing_saved_gives_empty_answers():
    assert load_profile() == {"fields": {}, "wrappers": {}, "liabilities": ""}


def test_saving_again_replaces_the_answers():
    save_profile({"spend": "1000"}, {"Alex|Broker": "Taxable"}, "Loan; 5")
    save_profile({"spend": "2000"}, {}, "")

    assert load_profile()["fields"]["spend"] == "2000"
    assert load_profile()["wrappers"] == {}


def test_saved_answers_are_exported():
    save_profile({"spend": "1000"}, {}, "")

    with zipfile.ZipFile(data_archive.create_export_zip()) as archive:
        assert "1000" in archive.read("data/ai_export_profile.json").decode()
