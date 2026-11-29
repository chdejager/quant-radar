"""Weekly and monthly counts, shares, and coverage-aware comparisons."""

from collections import Counter
from datetime import date, timedelta

import numpy as np
import pandas as pd


def coverage_for(db, scopes, start, end):
    missing = []
    for source, scope in scopes.items():
        intervals = db.execute("SELECT start,end FROM coverage WHERE source=? AND scope=? AND state='complete' "
                               "AND end>=? AND start<=? ORDER BY start",
                               (source, scope, str(start), str(end)))
        next_day = start
        for left, right in intervals:
            left, right = date.fromisoformat(left), date.fromisoformat(right)
            if left > next_day:
                break
            next_day = max(next_day, right + timedelta(days=1))
            if next_day > end:
                break
        if next_day <= end:
            missing.append(source)
    return missing


def periods(db, papers, topics, scopes, start, end, frequency):
    frame = pd.DataFrame(papers, columns=["published", "primary_topic", "classification"])
    frame["published"] = pd.to_datetime(frame["published"])
    frame["period"] = frame["published"].dt.to_period(frequency)
    counts = frame.groupby(["period", "primary_topic"]).size()
    modes = frame.groupby("period")["classification"].agg(lambda values: sorted(set(values)))
    rows = []
    for period in pd.period_range(start, end, freq=frequency):
        left, right = period.start_time.date(), period.end_time.date()
        n = {topic: int(counts.get((period, topic), 0)) for topic in topics}
        total = sum(n.values())
        missing = coverage_for(db, scopes, max(left, start), min(right, end))
        rows.append({"start": str(left), "end": str(right), "count": total, "topics": n,
                     "share": {topic: count / total if total else None for topic, count in n.items()},
                     "partial": left < start or right > end or bool(missing), "missing": missing,
                     "modes": modes.get(period, [])})
    if frequency == "W-SUN":
        for index, row in enumerate(rows):
            window = rows[max(0, index - 3):index + 1]
            row["rolling"] = (float(np.mean([item["count"] for item in window]))
                              if len(window) == 4 and not any(item["partial"] for item in window)
                              and len({tuple(item["modes"]) for item in window if item["count"]}) <= 1
                              and not any(len(item["modes"]) > 1 for item in window) else None)
    for index, row in enumerate(rows):
        prev = rows[index - 1] if index else None
        row["share_change"] = {
            topic: (row["share"][topic] - prev["share"][topic])
            for topic in topics if prev and not row["partial"] and not prev["partial"]
            and len(row["modes"]) == 1 and row["modes"] == prev["modes"]
            and row["count"] and prev["count"]
        }
    return rows


def emerging(weekly, topics, min_topic_count, min_period_papers):
    if len(weekly) < 8:
        return []
    before, after = weekly[-8:-4], weekly[-4:]
    window = before + after
    if any(row["partial"] for row in window):
        return []
    modes = {mode for row in window for mode in row["modes"]}
    if len(modes) != 1:
        return []
    totals = [sum(row["count"] for row in period) for period in (before, after)]
    if min(totals) < min_period_papers:
        return []
    result = []
    for topic in topics:
        if topic == "Other":
            continue
        old, new = (sum(row["topics"][topic] for row in period) for period in (before, after))
        old_share, new_share = old / totals[0], new / totals[1]
        if min(old, new) >= min_topic_count and new_share > old_share:
            result.append({"topic": topic, "before": old, "after": new,
                           "before_share": old_share, "after_share": new_share,
                           "change_pp": (new_share - old_share) * 100})
    return sorted(result, key=lambda row: row["change_pp"], reverse=True)


def analyze(db, papers, topics, scopes, start, end, settings):
    papers = [p for p in papers if str(start) <= p["published"] <= str(end)]
    weekly = periods(db, papers, topics, scopes, start, end, "W-SUN")
    monthly = periods(db, papers, topics, scopes, start, end, "M")
    return {
        "weekly": weekly, "monthly": monthly, "total": len(papers),
        "topics": dict(Counter(p["primary_topic"] for p in papers).most_common()),
        "methods": dict(Counter(m for p in papers for m in set(p["methodologies"])).most_common()),
        "assets": dict(Counter(a for p in papers for a in set(p["asset_classes"])).most_common()),
        "statuses": dict(Counter(p["status"] for p in papers)),
        "classifications": dict(Counter(p["classification"] for p in papers)),
        "emerging": emerging(weekly, topics, settings["min_topic_count"], settings["min_period_papers"]),
        "coverage": {source: "Partial or unavailable" if source in weekly[-1]["missing"] else "Complete"
                     for source in scopes},
        "coverage_changed": bool(db.execute(
            "SELECT 1 FROM coverage WHERE source NOT IN (SELECT value FROM json_each(?)) "
            "OR scope NOT IN (SELECT value FROM json_each(?)) LIMIT 1",
            (pd.Series(list(scopes), dtype=str).to_json(orient="values"),
             pd.Series(list(scopes.values()), dtype=str).to_json(orient="values")),
        ).fetchone()),
    }
