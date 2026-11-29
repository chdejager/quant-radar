"""arXiv Atom API adapter."""

from defusedxml import ElementTree

from src.ingestion.http import SourceError
from src.processing.storage import Paper, arxiv_key

URL = "https://export.arxiv.org/api/query"
NS = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom",
      "os": "http://a9.com/-/spec/opensearch/1.1/"}


def fetch(client, config, start, end, incremental):
    categories = " OR ".join(f"cat:{item}" for item in config["categories"])
    adjacent = " OR ".join(f"cat:{item}" for item in config["adjacent_categories"])
    keywords = " OR ".join(f'(ti:"{word}" OR abs:"{word}")' for word in config["keywords"])
    query = f"({categories} OR (({adjacent}) AND ({keywords})))"
    if not incremental:
        query += f" AND submittedDate:[{start:%Y%m%d}0000 TO {end:%Y%m%d}2359]"
    size = config["page_size"]
    for page in range(config["max_pages"]):
        feed = ElementTree.fromstring(client.get(URL, {
            "search_query": query, "start": page * size, "max_results": size,
            "sortBy": "lastUpdatedDate" if incremental else "submittedDate", "sortOrder": "descending",
        }, delay=3))
        total = feed.findtext("os:totalResults", namespaces=NS)
        if total is None:
            raise SourceError("arXiv response had no result count")
        entries = feed.findall("a:entry", NS)
        if entries and not entries[0].findtext("a:published", namespaces=NS):
            raise SourceError("arXiv returned an error entry")
        for entry in entries:
            def value(name):
                return " ".join(entry.findtext(name, default="", namespaces=NS).split())

            published, updated = value("a:published")[:10], value("a:updated")[:10]
            if incremental and updated < start.isoformat():
                return
            if incremental and updated > end.isoformat():
                continue
            identifier = arxiv_key(value("a:id"))
            venue = value("arxiv:journal_ref")
            yield Paper("arXiv", identifier, value("a:title"), published,
                        f"https://arxiv.org/abs/{identifier}",
                        authors=[author.findtext("a:name", default="", namespaces=NS)
                                 for author in entry.findall("a:author", NS)],
                        abstract=value("a:summary"), updated=updated, venue=venue,
                        doi=value("arxiv:doi"), arxiv=identifier, status="Preprint",
                        categories=[category.get("term") for category in entry.findall("a:category", NS)
                                    if category.get("term")])
        if not entries or page * size + len(entries) >= int(total):
            return
    raise SourceError("arXiv page limit reached")
