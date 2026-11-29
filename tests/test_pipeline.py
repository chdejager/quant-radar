import json
from contextlib import closing
from datetime import date

from main import load, main
from src.ingestion import news, research
from src.ingestion.http import SourceError
from src.processing.storage import Paper, connect


def test_demo_and_dry_run_are_isolated(tmp_path):
    output = tmp_path / "demo"
    db = tmp_path / "live.sqlite3"
    args = ["--demo", "--end", "2025-11-23", "--db", str(db), "--output", str(output)]
    assert main([*args, "--dry-run"]) == 0
    assert not output.exists()
    assert main(args) == 0
    assert not db.exists()
    assert {p.name for p in output.glob("*.html")} == {
        "index.html", "about.html", "trends.html", "archive.html", "library.html", "methodology.html",
    }
    assert len(list((output / "editions").glob("*.html"))) == 3
    assert "All papers, figures, market observations and news examples are synthetic." in (
        output / "index.html").read_text()
    for path in [output / "index.html", output / "library.html", *(output / "editions").glob("*.html")]:
        assert 'target="_blank"' not in path.read_text()
    assert 'class="briefing-themes"' in (output / "index.html").read_text()


def test_live_fallback_and_failed_edition_preserve_publication(tmp_path, monkeypatch):
    def fixture_arxiv(client, config, start, end, incremental):
        if end != date(2025, 11, 23):
            raise SourceError("fixture outage")
        yield Paper("arXiv", "2511.01234", "Portfolio optimization with trading costs",
                    "2025-11-19", "https://arxiv.org/abs/2511.01234",
                    categories=["q-fin.PM"], status="Preprint")

    sources = load("sources.yaml")
    monkeypatch.setattr(research, "ADAPTERS", {"arXiv": fixture_arxiv})
    for key in sources["research"]:
        sources["research"][key]["enabled"] = key == "arXiv"
    sources["news"] = {}
    import main as pipeline
    monkeypatch.setattr(pipeline, "load",
                        lambda name, folder="config": sources if name == "sources.yaml" else load(name, folder))
    monkeypatch.setenv("FRED_API_KEY", "")
    output = tmp_path / "site"
    db = tmp_path / "live.sqlite3"
    args = ["--no-llm", "--db", str(db), "--output", str(output)]
    assert main([*args, "--end", "2025-11-23"]) == 0
    homepage = (output / "index.html").read_bytes()
    assert b"Generated commentary is unavailable" in homepage
    assert b"Portfolio optimization with trading costs" in homepage
    link = 'href="https://arxiv.org/abs/2511.01234" target="_blank" rel="noopener noreferrer"'
    for path in ("index.html", "library.html", "editions/2025-11-23.html"):
        assert link in (output / path).read_text()
    assert main([*args, "--end", "2025-11-30"]) == 1
    assert (output / "index.html").read_bytes() == homepage
    with closing(connect(db)) as conn:
        saved, = conn.execute("SELECT payload FROM editions").fetchall()
        assert json.loads(saved[0])["end"] == "2025-11-23"


def test_rss_and_rdf_news_formats():
    rss = b"""<rss><channel><item><title>Monetary policy statement</title>
      <link>/release</link><pubDate>Thu, 20 Nov 2025 18:00:00 GMT</pubDate></item></channel></rss>"""
    rdf = b"""<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
      xmlns="http://purl.org/rss/1.0/" xmlns:dc="http://purl.org/dc/elements/1.1/">
      <channel/><item><title>Exchange liquidity</title><link>https://example.org/liquidity</link>
      <dc:date>2025-11-20T00:00:00Z</dc:date></item></rdf:RDF>"""
    one, = news.parse_feed(rss, "https://example.org/feed", "Example")
    two, = news.parse_feed(rdf, "https://example.org/feed", "Example")
    assert one["url"] == "https://example.org/release"
    assert one["tags"] == ["Monetary policy"]
    assert two["published"] == "2025-11-20"
    assert two["tags"] == ["Market structure"]
