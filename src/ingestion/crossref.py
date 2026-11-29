"""Crossref journal metadata and explicit preprint relationships."""

from src.ingestion.http import SourceError
from src.processing.storage import Paper, doi_key
from src.processing.text import strip_markup

URL = "https://api.crossref.org/works"


def complete_date(work):
    dates = []
    for field in ("published-online", "published-print", "published", "issued"):
        rows = (work.get(field) or {}).get("date-parts") or [[]]
        if len(rows[0]) == 3:
            dates.append("-".join(f"{part:02}" for part in rows[0]))
    return min(dates, default="")


def fetch(client, config, start, end, incremental):
    field = "index" if incremental else "pub"
    filters = [f"from-{field}-date:{start}", f"until-{field}-date:{end}", "type:journal-article"]
    filters.extend(f"issn:{venue}" for venue in config["venues"])
    size = config["page_size"]
    cursor = "*"
    for _ in range(config["max_pages"]):
        params = {"filter": ",".join(filters), "rows": size, "cursor": cursor}
        if client.contact:
            params["mailto"] = client.contact
        message = client.json(URL, params)["message"]
        items = message["items"]
        for item in items:
            doi = doi_key(item.get("DOI") or "")
            relation = item.get("relation") or {}
            yield Paper("Crossref", doi, (item.get("title") or [""])[0], complete_date(item),
                        item.get("URL") or f"https://doi.org/{doi}",
                        authors=[" ".join(filter(None, [a.get("given"), a.get("family"), a.get("name")]))
                                 for a in item.get("author", [])],
                        abstract=strip_markup(item.get("abstract") or ""),
                        updated=(item.get("indexed") or {}).get("date-time", "")[:10],
                        venue=(item.get("container-title") or [""])[0], doi=doi,
                        categories=item.get("subject") or [],
                        related_dois=[link["id"] for key in ("has-preprint", "is-preprint-of")
                                      for link in relation.get(key, []) if link.get("id-type") == "doi"])
        if len(items) < size:
            return
        cursor = message["next-cursor"]
    raise SourceError("Crossref page limit reached")
