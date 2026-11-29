"""Track source-specific watermarks and completeness."""

import hashlib
import json
import logging
import os
from datetime import date, timedelta

from defusedxml.ElementTree import ParseError
from defusedxml.common import DefusedXmlException

from src.ingestion import arxiv, crossref, openalex
from src.ingestion.http import SourceError
from src.processing.storage import now, store_paper

ADAPTERS = {"arXiv": arxiv.fetch, "OpenAlex": openalex.fetch, "Crossref": crossref.fetch}


def scopes(config):
    return {
        source: hashlib.sha256(json.dumps([settings, bool(os.getenv("OPENALEX_API_KEY"))
                                          if source == "OpenAlex" else None],
                                          sort_keys=True).encode()).hexdigest()
        for source, settings in config.items() if settings["enabled"]
    }


def ingest(db, client, config, start, end, overlap, explicit_start):
    for source, scope in scopes(config).items():
        high = db.execute("SELECT max(end) FROM coverage WHERE source=? AND scope=? AND state='complete'",
                          (source, scope)).fetchone()[0]
        incremental = bool(high and not explicit_start and date.fromisoformat(high) < end)
        since = max(start, date.fromisoformat(high) - timedelta(days=overlap)) if incremental else start
        if high and not explicit_start and date.fromisoformat(high) == end:
            logging.info("%s already has complete coverage through %s", source, end)
            continue
        if high and not explicit_start and date.fromisoformat(high) > end:
            logging.info("%s coverage watermark is after %s", source, end)
            continue
        state = "complete"
        valid = 0
        try:
            for paper in ADAPTERS[source](client, config[source], since, end, incremental):
                if paper.published >= start.isoformat() and paper.published <= end.isoformat():
                    valid += store_paper(db, paper, scope)
        except SourceError as exc:
            state = "partial"
            logging.warning("%s: %s", source, exc)
        except (ValueError, KeyError, TypeError, AttributeError, ParseError, DefusedXmlException) as exc:
            state = "partial"
            logging.warning("%s adapter failed (%s)", source, type(exc).__name__)
        db.execute("INSERT INTO coverage VALUES (?,?,?,?,?,?) ON CONFLICT(source,scope,start,end) "
                   "DO UPDATE SET state=excluded.state,checked=excluded.checked "
                   "WHERE coverage.state!='complete' OR excluded.state='complete'",
                   (source, scope, str(since), str(end), state, now()))
        db.commit()
        logging.info("%s: %d accepted records (%s)", source, valid, state)
