from datetime import date, timedelta

import pytest

from src.analytics.trends import analyze, coverage_for
from src.processing.storage import connect

START = date(2025, 1, 6)
END = START + timedelta(days=55)
SCOPE = {"arXiv": "baseline"}
TOPICS = ["Asset Pricing", "Risk Modeling"]
SETTINGS = {"min_topic_count": 4, "min_period_papers": 15}


def fixture_papers():
    return [{"published": str(START + timedelta(weeks=week)), "primary_topic": topic,
             "classification": "LLM", "methodologies": ["Econometrics", "Econometrics"],
             "asset_classes": ["Equities"], "status": "Preprint"}
            for week in range(8)
            for topic, count in zip(TOPICS, (2, 8) if week < 4 else (5, 5))
            for _ in range(count)]


def mark(db, start, end, state="complete"):
    db.execute("INSERT OR REPLACE INTO coverage VALUES (?,?,?,?,?,?)",
               ("arXiv", "baseline", str(start), str(end), state, "test"))


def test_normalized_growth_and_rolling_counts():
    with connect(None) as db:
        mark(db, START, END)
        stats = analyze(db, fixture_papers(), TOPICS, SCOPE, START, END, SETTINGS)
        assert stats["total"] == 80
        assert stats["methods"] == {"Econometrics": 80}
        assert stats["weekly"][3]["rolling"] == 10
        assert stats["weekly"][4]["share_change"]["Asset Pricing"] == pytest.approx(0.3)
        assert stats["emerging"][0]["change_pp"] == pytest.approx(30)
        assert stats["monthly"][0]["partial"]


def test_coverage_gap_and_minimum_counts_block_emerging_topics():
    with connect(None) as db:
        mark(db, START, END - timedelta(days=7))
        mark(db, END - timedelta(days=6), END, "partial")
        assert coverage_for(db, SCOPE, START, END) == ["arXiv"]
        stats = analyze(db, fixture_papers(), TOPICS, SCOPE, START, END, SETTINGS)
        assert stats["weekly"][-1]["partial"]
        assert stats["weekly"][-1]["rolling"] is None
        assert not stats["emerging"]
        mark(db, END - timedelta(days=6), END)
        assert not coverage_for(db, SCOPE, START, END)
        stats = analyze(db, fixture_papers(), TOPICS, SCOPE, START, END, SETTINGS | {"min_topic_count": 9})
        assert not stats["emerging"]
