"""OpenAlex Works API adapter."""

import os
from datetime import timedelta

from src.ingestion.http import SourceError
from src.processing.storage import Paper, arxiv_key, safe_url

URL = "https://api.openalex.org/works"
FIELDS = ("id,display_name,publication_date,updated_date,doi,primary_location,best_oa_location,locations,"
          "authorships,abstract_inverted_index,type,topics")


def abstract_text(index):
    return " ".join(word for _, word in sorted(
        (position, word) for word, positions in (index or {}).items() for position in positions
    ))


def fetch(client, config, start, end, incremental):
    api_key = os.getenv("OPENALEX_API_KEY")
    sync = incremental and config["paid_sync"]
    if sync and not api_key:
        raise SourceError("OpenAlex paid sync requires an API key")
    if incremental and not sync:
        start -= timedelta(days=config["publication_overlap_days"])
    field = "updated_date" if sync else "publication_date"
    limited = False
    slice_days = 14 if api_key else 7
    while start <= end:
        left = max(start, end - timedelta(days=slice_days - 1))
        filters = f"from_{field}:{left},to_{field}:{end},type:article|preprint"
        # Prioritize recent papers if the daily request allowance is exhausted during a backfill.
        limited |= (yield from fetch_window(client, config, filters, api_key))
        end = left - timedelta(days=1)
    if limited:
        raise SourceError("OpenAlex results truncated by page limit or anonymous access")


def fetch_window(client, config, filters, api_key):
    limited = False
    for query in config["queries"]:
        cursor = "*"
        total = None
        seen = 0
        for _ in range(config["max_pages"] if api_key else 1):
            params = {"search.title_and_abstract": query, "filter": filters, "cursor": cursor,
                      "per_page": config["page_size"], "select": FIELDS}
            if api_key:
                params["api_key"] = api_key
            page = client.json(URL, params)
            total = page["meta"]["count"] if total is None else total
            items = page["results"]
            seen += len(items)
            for item in items:
                loc = item.get("primary_location") or {}
                source = loc.get("source") or {}
                arxiv = next((identifier for location in (item.get("locations") or [])
                              if (identifier := arxiv_key(location.get("landing_page_url") or ""))), "")
                doi = item.get("doi") or ""
                open_location = item.get("best_oa_location") or {}
                url = safe_url(loc.get("landing_page_url")) or safe_url(doi)
                open_url = safe_url(open_location.get("pdf_url")) or safe_url(open_location.get("landing_page_url"))
                yield Paper("OpenAlex", item["id"], item.get("display_name") or "",
                            item.get("publication_date") or "", url,
                            authors=[a["author"]["display_name"] for a in item.get("authorships", [])
                                     if a["author"].get("display_name")],
                            abstract=abstract_text(item.get("abstract_inverted_index")),
                            updated=(item.get("updated_date") or "")[:10],
                            doi=doi, arxiv=arxiv, open_url=open_url, venue=source.get("display_name") or "",
                            status="Preprint" if source.get("is_preprint_repository") or item.get("type") == "preprint" else "Published",
                            categories=[t["display_name"] for t in item.get("topics", []) if t.get("display_name")])
            cursor = page["meta"].get("next_cursor")
            if not cursor or not items or seen >= total:
                break
        limited |= seen < total
    return limited
