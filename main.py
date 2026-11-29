"""QuantRadar entry point for collection, analysis, and static publication."""

import argparse
import fcntl
import json
import logging
import os
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import yaml
from dotenv import load_dotenv

from src.analytics.trends import analyze
from src.classification.llm import LLM
from src.classification.papers import classified_papers, classify
from src.ingestion import markets, news, research
from src.ingestion.http import Client
from src.processing.storage import connect, now, papers
from src.publishing import demo, site
from src.synthesis import briefing

BASE = Path(__file__).resolve().parent
LOG = logging.getLogger("quantradar")


def load(name, folder="config"):
    path = BASE / folder / name
    text = path.read_text(encoding="utf-8")
    return yaml.safe_load(text) if name.endswith(".yaml") else text


def closed_week():
    today = datetime.now(timezone.utc).date()
    return today - timedelta(days=today.weekday() + 1)


@contextmanager
def lock_database(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(path.suffix + ".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def make_edition(db, start, end, history_start, relevant, topics, scopes, sources, settings,
                 llm, context, synthetic=False):
    stats = analyze(db, relevant, topics, scopes, history_start, end, settings)
    for_week = [p for p in relevant if str(start) <= p["published"] <= str(end)]
    if not for_week:
        raise ValueError(f"No relevant papers in {start} to {end}; publication was preserved")
    developments = news.developments(db, start, end)
    indicators = markets.overview(db, sources["markets"], end, demo=synthetic)
    if synthetic:
        report, evidence, selected = demo.briefing(for_week, developments, stats)
    else:
        report, evidence, selected = briefing.draft(llm, settings["llm"], load("briefing.txt", "prompts"),
                                                    for_week, developments, indicators, stats)
    # Raw abstracts are used by the pipeline. Edition snapshots only need the fields on the site.
    for item in selected:
        item["paper"] = {key: value for key, value in item["paper"].items() if key != "abstract"}
    return {"start": str(start), "end": str(end), "history_start": str(history_start), "updated": now(),
            "demo": synthetic, "current_count": len(for_week), "analytics": stats, "briefing": report,
            "selected": selected, "evidence": evidence, "news": developments, "markets": indicators,
            "context_coverage": context,
            "commentary_label": ("Synthetic editorial example" if synthetic else
                                 "AI-generated commentary" if report["picks"] else "Based on topic counts")}


def store_edition(db, edition):
    row = db.execute("SELECT payload FROM editions WHERE end=?", (edition["end"],)).fetchone()
    if row:
        prior = json.loads(row[0])
        if (prior["briefing"]["picks"] and not edition["briefing"]["picks"]) or (
            prior["briefing"]["executive"] and not edition["briefing"]["executive"]
        ):
            LOG.warning("Original edition retained because generated commentary is unavailable")
            return
        formerly_complete = {source for source, state in prior["analytics"]["coverage"].items()
                             if state == "Complete"}
        now_complete = {source for source, state in edition["analytics"]["coverage"].items()
                        if state == "Complete"}
        if not formerly_complete <= now_complete:
            LOG.warning("Original edition retained because research coverage declined")
            return
        if prior["updated"] == edition["updated"] and prior == edition:
            return
    with db:
        db.execute("INSERT OR REPLACE INTO editions VALUES (?,?)", (edition["end"], json.dumps(edition)))


def publish(db, output, library, topics, limit):
    editions = [json.loads(row[0]) for row in db.execute("SELECT payload FROM editions ORDER BY end DESC")]
    if not editions:
        raise ValueError("No completed edition is available. Run synthesis before publishing.")
    site.render(BASE, output, editions, library, topics, limit)
    LOG.info("Rendered %d edition(s) to %s", len(editions), output)


def run_demo(output, start, end, settings, topics, sources):
    demo_scopes = {"Synthetic research": "demo-v1"}
    with closing(connect(None)) as db:
        labels = demo.seed(db, start, end, demo_scopes)
        library = []
        for paper in papers(db):
            label = labels[paper["title"]]
            topic = label["primary_topic"] if label["primary_topic"] in topics else "Other"
            library.append({**paper, **label, "primary_topic": topic, "url": ""})
        for weeks_ago in (2, 1, 0):
            cutoff = end - timedelta(weeks=weeks_ago)
            left = cutoff - timedelta(days=6)
            if left < start and weeks_ago:
                continue
            item = make_edition(db, left, cutoff, start, library, topics, demo_scopes, sources, settings,
                                None, {"Synthetic news and market observations": "Simulated"}, synthetic=True)
            store_edition(db, item)
        publish(db, output, library, topics, settings["library_limit"])


def run_live(db, args, window_start, start, end, settings, topics, sources):
    stage = args.stage
    scopes = research.scopes(sources["research"])
    if stage in ("all", "research", "context"):
        client = Client(db, os.getenv("CONTACT_EMAIL", ""))
        try:
            if stage in ("all", "research"):
                research.ingest(db, client, sources["research"], window_start, end,
                                settings["incremental_overlap_days"], bool(args.start))
            if stage in ("all", "context"):
                context = news.ingest(db, client, sources["news"], start, end)
                context.update(markets.ingest(db, client, sources["markets"], end))
                with db:
                    db.execute("INSERT OR REPLACE INTO context_runs VALUES (?,?)", (str(end), json.dumps(context)))
        finally:
            with db:
                client.prune()
            client.session.close()
    if stage in ("research", "context"):
        return
    paper_records = papers(db, scopes)
    llm = LLM(db, settings["llm"], not args.no_llm)
    prompt = load("classify.txt", "prompts")
    if stage in ("all", "classify"):
        allowance = llm.remaining
        cost_allowance = llm.cost_limit
        if stage == "all":
            llm.remaining = max(0, allowance - allowance // 4)
            if cost_allowance is not None:
                llm.cost_limit = cost_allowance * 0.75
        before = llm.remaining
        classification_start = start if args.classify_latest_week else window_start
        classify(db, paper_records, topics, llm, settings["llm"], prompt, str(classification_start), str(end))
        llm.remaining = allowance - (before - llm.remaining)
        llm.cost_limit = cost_allowance
    if stage == "classify":
        llm.report_usage()
        return
    relevant = classified_papers(db, paper_records, topics, llm, prompt, settings["relevance_threshold"])
    if stage == "analyze":
        print(json.dumps(analyze(db, relevant, topics, scopes, window_start, end, settings), indent=2))
    if stage in ("all", "synthesize"):
        row = db.execute("SELECT payload FROM context_runs WHERE end=?", (str(end),)).fetchone()
        context = json.loads(row[0]) if row else {"Market and news collection": "No run recorded for this week"}
        edition = make_edition(db, start, end, window_start, relevant, topics, scopes, sources,
                               settings, llm, context)
        store_edition(db, edition)
    llm.report_usage()
    if stage in ("all", "publish"):
        latest = db.execute("SELECT max(end) FROM editions").fetchone()[0]
        library = [p for p in relevant if latest and p["published"] <= latest]
        publish(db, args.output, library, topics, settings["library_limit"])


def main(argv=None):
    load_dotenv(BASE / ".env")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stage", choices=("all", "research", "context", "classify", "analyze", "synthesize", "publish"),
                        default="all")
    parser.add_argument("--start", type=date.fromisoformat, help="Explicit research history start, inclusive")
    parser.add_argument("--end", type=date.fromisoformat, help="Reporting week end (a completed Sunday, inclusive)")
    parser.add_argument("--db", type=Path, default=BASE / "data/quantradar.sqlite3")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--demo", action="store_true", help="Build isolated synthetic examples without networking")
    parser.add_argument("--no-llm", action="store_true", help="Reuse stored classifications and skip OpenAI calls")
    parser.add_argument("--classification-limit", type=int, help="Override the number of classification attempts")
    parser.add_argument("--classify-latest-week", action="store_true", help="Classify papers from the reporting week only")
    parser.add_argument("--llm-budget-usd", type=float, help="Limit estimated OpenAI cost for this run")
    parser.add_argument("--dry-run", action="store_true", help="Show the execution plan without network or database writes")
    args = parser.parse_args(argv)
    if args.demo and args.stage != "all":
        parser.error("--demo builds all stages in memory")
    settings, topics, sources = (load(name) for name in ("settings.yaml", "topics.yaml", "sources.yaml"))
    if args.classification_limit is not None:
        if args.classification_limit < 0:
            parser.error("--classification-limit must be nonnegative")
        settings["llm"]["papers_per_run"] = args.classification_limit
    if args.llm_budget_usd is not None:
        if not 0 < args.llm_budget_usd < float("inf"):
            parser.error("--llm-budget-usd must be positive and finite")
        settings["llm"]["max_run_cost_usd"] = args.llm_budget_usd
    if "Other" not in topics:
        parser.error("config/topics.yaml requires the Other fallback topic")
    end = args.end or closed_week()
    if end.weekday() != 6 or (not args.demo and end > closed_week()):
        parser.error("--end must be a completed Sunday")
    start = end - timedelta(days=6)
    window_start = args.start or end - timedelta(days=settings["history_days"] - 1)
    if window_start > start:
        parser.error("--start must include the entire reporting week")
    args.output = args.output or BASE / ("dist-demo" if args.demo else "dist")
    if args.dry_run:
        enabled = not (args.demo or args.no_llm) and bool(os.getenv("OPENAI_API_KEY"))
        print(f"Mode: {'demo' if args.demo else 'live'} | Stage: {args.stage} | OpenAI enabled: {enabled}\n"
              f"Research window: {window_start} through {end} | Reporting week: {start} through {end}\n"
              f"Database: {'in memory' if args.demo else args.db} | Output: {args.output}")
        return 0
    try:
        if args.demo:
            run_demo(args.output, window_start, end, settings, topics, sources)
        else:
            with lock_database(args.db), closing(connect(args.db)) as db:
                run_live(db, args, window_start, start, end, settings, topics, sources)
    except (ValueError, OSError) as exc:
        LOG.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    raise SystemExit(main())
