"""FRED observations, conservative publishing defaults and dated comparisons."""

import math
import logging
import os
from datetime import date, timedelta

import pandas as pd

from src.ingestion.http import SourceError
from src.processing.storage import now

ENDPOINT = "https://api.stlouisfed.org/fred/series/observations"


def ingest(db, client, config, end):
    key = os.getenv("FRED_API_KEY")
    if not key:
        return {"FRED": "Skipped · FRED_API_KEY unavailable"}
    coverage = {}
    for series, settings in config.items():
        if not settings["publish"]:
            continue
        try:
            body = client.json(ENDPOINT, {"api_key": key, "file_type": "json", "series_id": series,
                                         "observation_start": str(end - timedelta(days=50)),
                                         "observation_end": str(end)})
            values = []
            fetched = now()
            for observation in body["observations"]:
                try:
                    value = float(observation["value"])
                    observed = date.fromisoformat(observation["date"])
                except (TypeError, ValueError):
                    continue
                if math.isfinite(value) and observed <= end:
                    values.append((series, str(observed), value, fetched))
            with db:
                db.executemany("INSERT OR REPLACE INTO observations VALUES (?,?,?,?)", values)
            coverage[f'FRED · {settings["name"]}'] = "Checked" if values else "No usable observations"
        except SourceError as exc:
            logging.warning("%s: %s", series, exc)
            coverage[f'FRED · {settings["name"]}'] = "Unavailable at collection"
        except (KeyError, TypeError, ValueError) as exc:
            logging.warning("%s response failed (%s)", series, type(exc).__name__)
            coverage[f'FRED · {settings["name"]}'] = "Invalid source response"
    return coverage


def overview(db, config, end, demo=False):
    result = []
    for series, settings in config.items():
        url = "" if demo else f"https://fred.stlouisfed.org/series/{series}"
        basis = settings.get("change", "%")
        item = {"series": series, "name": settings["name"], "unit": settings["unit"], "url": url,
                "value": None, "week": None, "month": None, "observed": "", "retrieved": "",
                "state": "Missing" if settings["publish"] or demo else "Source link",
                "change_unit": basis}
        if settings["publish"] or demo:
            def latest(cutoff):
                return db.execute("SELECT observed,value,retrieved FROM observations WHERE series=? "
                                  "AND observed<=? ORDER BY observed DESC LIMIT 1",
                                  (series, str(cutoff))).fetchone()

            last = latest(end)
            if last:
                observed = date.fromisoformat(last[0])
                stale = (end - observed).days > 7
                item.update(observed=last[0], value=last[1], retrieved=last[2],
                            state="Stale" if stale else "Available")
                for interval, cutoff in [("week", end - timedelta(days=7)),
                                         ("month", (pd.Timestamp(end) - pd.DateOffset(months=1)).date())]:
                    prior = latest(cutoff)
                    if not stale and prior and last[0] != prior[0] and (
                        cutoff - date.fromisoformat(prior[0])
                    ).days <= 7:
                        if basis == "pp":
                            item[interval] = last[1] - prior[1]
                        elif prior[1]:
                            item[interval] = (last[1] / prior[1] - 1) * 100
        result.append(item)
    return result
