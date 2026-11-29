from datetime import date
from unittest.mock import Mock

import pytest

from src.ingestion import markets, research
from src.processing.storage import Paper, connect, papers


def test_market_changes_dates_and_missing_values(monkeypatch):
    monkeypatch.setenv("FRED_API_KEY", "fixture")
    client = Mock()
    client.json.return_value = {"observations": [
        {"date": "2025-10-21", "value": "4.08"},
        {"date": "2025-11-14", "value": "4.12"},
        {"date": "2025-11-21", "value": "4.25"},
        {"date": "2025-11-22", "value": "."},
    ]}
    config = {"DGS10": {"name": "10-year yield", "unit": "%", "change": "pp", "publish": True},
              "SP500": {"name": "S&P 500", "unit": "index points", "publish": False}}
    with connect(None) as db:
        end = date(2025, 11, 23)
        assert markets.ingest(db, client, config, end) == {"FRED · 10-year yield": "Checked"}
        rate, index = markets.overview(db, config, end)
        assert rate["observed"] == "2025-11-21"
        assert rate["week"] == pytest.approx(0.13)
        assert rate["month"] == pytest.approx(0.17)
        assert rate["change_unit"] == "pp"
        assert index["state"] == "Source link"
        client.json.assert_called_once()
        stale, _ = markets.overview(db, config, date(2025, 12, 7))
        assert stale["state"] == "Stale" and stale["week"] is None


def test_research_watermark_advances_and_skips_completed_period(monkeypatch):
    runs = []

    def fetch(client, config, start, end, incremental):
        runs.append((start, end, incremental))
        yield Paper("arXiv", f"id-{end}", f"Topic {end}", str(end), "https://arxiv.org/abs/2511.01234",
                    arxiv="2511.01234")

    monkeypatch.setattr(research, "ADAPTERS", {"arXiv": fetch})
    config = {"arXiv": {"enabled": True}}
    start = date(2025, 6, 1)
    with connect(None) as db:
        research.ingest(db, None, config, start, date(2025, 11, 16), 7, False)
        research.ingest(db, None, config, start, date(2025, 11, 23), 7, False)
        research.ingest(db, None, config, start, date(2025, 11, 23), 7, False)
        assert runs == [(start, date(2025, 11, 16), False),
                        (date(2025, 11, 9), date(2025, 11, 23), True)]
        paper, = papers(db, research.scopes(config))
        assert paper["published"] == "2025-11-16"
