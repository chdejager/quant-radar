"""Render all pages offline. Replace the output only after rendering succeeds."""

import re
import shutil
import tempfile
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import plotly
from jinja2 import Environment, FileSystemLoader, select_autoescape

from src.processing.storage import paper_link
from src.publishing import charts

NAV = [
    ("home", "Briefing", "index.html"), ("library", "Research Library", "library.html"),
    ("trends", "Research Trends", "trends.html"), ("archive", "Archive", "archive.html"),
    ("methodology", "Methodology", "methodology.html"), ("about", "About", "about.html"),
]
PAGES = {
    "library": ("Research Library", "Research index", "Search papers by title, author, topic, or methodology."),
    "trends": ("Research Trends", "Research analytics", "Follow the volume and composition of quantitative finance research."),
    "archive": ("Edition Archive", "The weekly briefing", "Browse previous issues of QuantRadar."),
    "methodology": ("Methodology", "Sources and methods", "How QuantRadar collects, classifies and compares research."),
    "about": ("About QuantRadar", "The publication", "A weekly view of quantitative finance research and the markets it studies."),
}


def human_date(value):
    day = date.fromisoformat(value)
    return f"{day:%b} {day.day}, {day.year}"


def human_range(left, right):
    start, end = date.fromisoformat(left), date.fromisoformat(right)
    if start.year != end.year:
        return f"{human_date(left)} – {human_date(right)}"
    if start.month == end.month:
        return f"{start:%b} {start.day}–{end.day}, {end.year}"
    return f"{start:%b} {start.day} – {human_date(right)}"


def human_timestamp(value):
    stamp = datetime.fromisoformat(value).astimezone(ZoneInfo("America/Chicago"))
    return f"{human_date(stamp.date().isoformat())} · {stamp:%H:%M %Z}"


def render(base, output, editions, papers, topics, limit):
    edition = editions[0]
    env = Environment(loader=FileSystemLoader(base / "templates"), autoescape=select_autoescape(),
                      trim_blocks=True, lstrip_blocks=True)
    env.filters.update(human_date=human_date, human_range=human_range, human_timestamp=human_timestamp,
                       paper_link=paper_link)
    output = output.resolve()
    marker = ".quantradar-build"
    if output.exists() and (not output.is_dir() or (any(output.iterdir()) and not (output / marker).is_file())):
        raise ValueError(f"Choose an empty output directory or an existing QuantRadar build: {output}")
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".quantradar-", dir=output.parent) as work:
        work = Path(work)
        target = work / "site"
        target.mkdir()
        (target / "editions").mkdir()
        shutil.copytree(base / "static", target / "assets")
        shutil.copyfile(Path(plotly.__file__).parent / "package_data" / "plotly.min.js",
                        target / "assets/js/plotly.min.js")
        (target / ".nojekyll").touch()
        (target / marker).touch()

        def write(path, template, active, **data):
            root = "../" if path.startswith("editions/") else ""
            common = {"edition": edition, "navigation": NAV, "active": active, "root": root, "charts": {}}
            (target / path).write_text(env.get_template(template).render(common | data), encoding="utf-8")

        for item in editions:
            if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", item["end"]):
                raise ValueError("Invalid archive edition date")
            figures = {
                "weekly": charts.activity(item["analytics"]["weekly"][-12:], "week", rolling=True),
                "topics": charts.topic_bars(item["analytics"]["topics"]),
            }
            write(f'editions/{item["end"]}.html', "edition.html", "archive",
                  title=f'Edition of {human_date(item["end"])}', edition=item, charts=figures)
            if item is edition:
                write("index.html", "edition.html", "home", title="QuantRadar", charts=figures)
        leading = list(edition["analytics"]["topics"])[:5]
        for active, (title, eyebrow, description) in PAGES.items():
            figures = {}
            if active == "trends":
                stats = edition["analytics"]
                figures = {"weekly": charts.activity(stats["weekly"], "week", rolling=True),
                           "monthly": charts.activity(stats["monthly"], "month"),
                           "shares": charts.topic_history(stats["weekly"], leading)}
            write(f"{active}.html", "secondary.html", active, title=title, eyebrow=eyebrow,
                  description=description, editions=editions, papers=papers[:limit],
                  topics=topics, capped=len(papers) > limit, leading=leading, charts=figures)
        backup = work / "previous"
        if output.exists():
            output.rename(backup)
        try:
            target.rename(output)
        except OSError:
            if backup.exists():
                backup.rename(output)
            raise
