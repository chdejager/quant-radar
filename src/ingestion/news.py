"""Ingest headlines and contextual tags from official public feeds."""

import json
import logging
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

from defusedxml import ElementTree
from defusedxml.common import DefusedXmlException

from src.ingestion.http import SourceError
from src.processing.storage import now, safe_url

RSS1 = "{http://purl.org/rss/1.0/}"
DC = "{http://purl.org/dc/elements/1.1/}"

TAGS = {
    "Monetary policy": ("monetary policy", "fomc", "interest rate", "central bank"),
    "Equities": ("equity", "equities", " stock", "securities market"),
    "Volatility": ("volatility", "vix", "uncertainty"),
    "Macroeconomics": ("inflation", "employment", "economic growth", "economic outlook"),
    "Technology": ("artificial intelligence", "technology", "machine learning", "cyber"),
    "Regulation": ("rule", "regulat", "supervis", "enforcement"),
    "Digital assets": ("crypto", "digital asset", "stablecoin", "bitcoin", "token"),
    "Market structure": ("liquid", "market structure", "clearing", "exchange", "settlement"),
}


def parse_feed(body, feed_url, source):
    root = ElementTree.fromstring(body)
    channel = root.find("channel")
    namespace = "" if channel is not None else RSS1
    if channel is None:
        if root.find(RSS1 + "channel") is None:
            raise ValueError("RSS channel missing")
        channel = root
    for item in channel.findall(namespace + "item"):
        title = " ".join(item.findtext(namespace + "title", "").split())
        link = item.findtext(namespace + "link", "").strip()
        url = safe_url(urljoin(feed_url, link)) if link else ""
        try:
            stamp = (datetime.fromisoformat(item.findtext(DC + "date", "")) if namespace
                     else parsedate_to_datetime(item.findtext("pubDate", "")))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            stamp = stamp.astimezone(timezone.utc)
        except (TypeError, ValueError, OverflowError):
            continue
        if title and url:
            tags = [tag for tag, terms in TAGS.items() if any(term in title.casefold() for term in terms)]
            yield {"title": title, "url": url, "published": stamp.date().isoformat(),
                   "timestamp": stamp.isoformat(), "retrieved": now(), "source": source, "tags": tags}


def ingest(db, client, config, start, end):
    result = {}
    for source, settings in config.items():
        if settings.get("requires_contact") and not client.contact:
            result[source] = "Skipped · CONTACT_EMAIL required"
            continue
        try:
            items = list(parse_feed(client.get(settings["url"], ttl=1800), settings["url"], source))
            with db:
                for item in items:
                    db.execute("INSERT OR REPLACE INTO news VALUES (?,?,?)",
                               (item["url"], item["published"], json.dumps(item)))
            in_week = sum(str(start) <= item["published"] <= str(end) for item in items)
            result[source] = f"Feed checked · {in_week} {'item' if in_week == 1 else 'items'} in week"
            if items and min(date.fromisoformat(item["published"]) for item in items) > start:
                result[source] += " · older entries may be missing"
        except SourceError as exc:
            logging.warning("%s: %s", source, exc)
            result[source] = "Unavailable at collection"
        except (ValueError, ElementTree.ParseError, DefusedXmlException) as exc:
            logging.warning("%s feed failed (%s)", source, type(exc).__name__)
            result[source] = "Unavailable at collection"
    return result


def developments(db, start, end, limit=12):
    items = [json.loads(row[0]) for row in db.execute(
        "SELECT payload FROM news WHERE published BETWEEN ? AND ? ORDER BY published DESC, url",
        (str(start), str(end)),
    )]
    return sorted(items, key=lambda item: (bool(item["tags"]), item["timestamp"]), reverse=True)[:limit]
