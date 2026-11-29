"""SQLite persistence and canonical research identities."""

import json
import re
import sqlite3
import unicodedata
from dataclasses import asdict, dataclass, field
from datetime import date, datetime, timezone
from urllib.parse import quote, unquote, urlsplit


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def safe_url(value):
    try:
        parsed = urlsplit(value or "")
    except ValueError:
        return ""
    return value if parsed.scheme in {"http", "https"} and parsed.hostname and not parsed.username else ""


def title_key(title):
    text = unicodedata.normalize("NFKC", title).casefold()
    return " ".join(re.findall(r"[^\W_]+", text))


def doi_key(doi):
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", unquote(doi).strip().lower())


def arxiv_key(value):
    value = re.sub(r"^(?:https?://(?:export\.)?arxiv\.org/(?:abs|pdf)/|arxiv:)", "", value.lower())
    value = re.sub(r"(?:v\d+)?(?:\.pdf)?$", "", value)
    return value if re.fullmatch(r"(?:\d{4}\.\d{4,5}|[a-z.-]+/\d{7})", value) else ""


def paper_link(paper):
    """Prefer a known open copy, including links derived from source identifiers."""
    open_url = safe_url(paper.get("open_url"))
    if open_url:
        return open_url
    arxiv = arxiv_key(paper.get("arxiv") or "")
    if arxiv:
        return f"https://arxiv.org/abs/{arxiv}"
    url = safe_url(paper.get("url"))
    if url and urlsplit(url).hostname not in {"openalex.org", "api.openalex.org"}:
        return url
    doi = doi_key(paper.get("doi") or "")
    if re.fullmatch(r"10\.\d{4,9}/\S+", doi):
        return "https://doi.org/" + quote(doi, safe="/")
    return ""


@dataclass
class Paper:
    source: str
    source_id: str
    title: str
    published: str
    url: str
    authors: list[str] = field(default_factory=list)
    abstract: str = ""
    updated: str = ""
    venue: str = ""
    doi: str = ""
    arxiv: str = ""
    status: str = "Published"
    categories: list[str] = field(default_factory=list)
    related_dois: list[str] = field(default_factory=list)
    retrieved: str = field(default_factory=now)
    open_url: str = ""


def connect(path):
    if path is not None:
        path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path if path is not None else ":memory:")
    db.row_factory = sqlite3.Row
    db.executescript("""
        PRAGMA foreign_keys = ON;
        CREATE TABLE IF NOT EXISTS papers (id INTEGER PRIMARY KEY AUTOINCREMENT);
        CREATE TABLE IF NOT EXISTS identities (
            kind TEXT, value TEXT, paper_id INTEGER REFERENCES papers(id),
            PRIMARY KEY (kind, value)
        );
        CREATE TABLE IF NOT EXISTS records (
            source TEXT, source_id TEXT, paper_id INTEGER REFERENCES papers(id),
            payload TEXT NOT NULL, PRIMARY KEY (source, source_id)
        );
        CREATE TABLE IF NOT EXISTS record_scopes (
            source TEXT, source_id TEXT, scope TEXT, PRIMARY KEY (source, source_id, scope)
        );
        CREATE INDEX IF NOT EXISTS records_paper ON records(paper_id);
        CREATE TABLE IF NOT EXISTS fetches (
            cache_key TEXT PRIMARY KEY, fetched REAL NOT NULL, body BLOB NOT NULL
        );
        CREATE TABLE IF NOT EXISTS coverage (
            source TEXT, scope TEXT, start TEXT, end TEXT, state TEXT, checked TEXT,
            PRIMARY KEY (source, scope, start, end)
        );
        CREATE TABLE IF NOT EXISTS llm_cache (cache_key TEXT PRIMARY KEY, payload TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS classifications (
            paper_id INTEGER PRIMARY KEY REFERENCES papers(id), fingerprint TEXT, payload TEXT
        );
        CREATE TABLE IF NOT EXISTS news (url TEXT PRIMARY KEY, published TEXT, payload TEXT);
        CREATE TABLE IF NOT EXISTS observations (
            series TEXT, observed TEXT, value REAL, retrieved TEXT,
            PRIMARY KEY (series, observed)
        );
        CREATE TABLE IF NOT EXISTS context_runs (end TEXT PRIMARY KEY, payload TEXT);
        CREATE TABLE IF NOT EXISTS editions (end TEXT PRIMARY KEY, payload TEXT);
    """)
    return db


def store_paper(db, paper, scope=None):
    if not paper.source_id or not title_key(paper.title) or (paper.url and not safe_url(paper.url)):
        return False
    try:
        date.fromisoformat(paper.published)
    except (TypeError, ValueError):
        return False

    aliases = {("source", f"{paper.source}:{paper.source_id}"), ("title", title_key(paper.title))}
    aliases.update(("doi", doi_key(value)) for value in [paper.doi, *paper.related_dois] if value)
    arxiv = arxiv_key(paper.arxiv or paper.url)
    if arxiv:
        aliases.add(("arxiv", arxiv))
    ids = set()
    for alias in aliases:
        row = db.execute("SELECT paper_id FROM identities WHERE kind=? AND value=?", alias).fetchone()
        if row:
            ids.add(row[0])
    if ids:
        paper_id = min(ids)
        for duplicate in ids - {paper_id}:
            db.execute("UPDATE records SET paper_id=? WHERE paper_id=?", (paper_id, duplicate))
            db.execute("UPDATE identities SET paper_id=? WHERE paper_id=?", (paper_id, duplicate))
            db.execute("DELETE FROM classifications WHERE paper_id=?", (duplicate,))
            db.execute("DELETE FROM papers WHERE id=?", (duplicate,))
    else:
        paper_id = db.execute("INSERT INTO papers DEFAULT VALUES").lastrowid
    db.executemany("INSERT OR IGNORE INTO identities VALUES (?,?,?)",
                   [(kind, value, paper_id) for kind, value in aliases])
    db.execute("INSERT OR REPLACE INTO records VALUES (?,?,?,?)",
               (paper.source, paper.source_id, paper_id, json.dumps(asdict(paper))))
    if scope:
        db.execute("INSERT OR IGNORE INTO record_scopes VALUES (?,?,?)", (paper.source, paper.source_id, scope))
    return True


def papers(db, scopes=None):
    grouped = {}
    query = "SELECT records.paper_id, records.payload FROM records"
    params = ()
    if scopes is not None:
        query += """ WHERE EXISTS (
            SELECT 1 FROM record_scopes AS marks JOIN json_each(?) AS active
            ON marks.source=active.key AND marks.scope=active.value
            WHERE marks.source=records.source AND marks.source_id=records.source_id
        )"""
        params = (json.dumps(scopes),)
    for row in db.execute(query + " ORDER BY records.source, records.source_id", params):
        grouped.setdefault(row[0], []).append(json.loads(row[1]))
    result = []
    for paper_id, versions in grouped.items():
        ranked = sorted(versions, key=lambda p: (
            p["status"] == "Published", bool(p["doi"]), bool(p["venue"]), bool(p["abstract"]), p["updated"]
        ), reverse=True)
        paper = dict(ranked[0])
        for key in ("abstract", "authors", "doi", "arxiv", "venue"):
            paper[key] = next((p[key] for p in ranked if p[key]), paper[key])
        paper.update(
            id=paper_id,
            open_url=next((p["open_url"] for p in ranked if safe_url(p.get("open_url"))), ""),
            venue_date=next((p["published"] for p in ranked if p["venue"]), ranked[0]["published"]),
            published=min(p["published"] for p in versions),
            updated=max(p["updated"] for p in versions),
            retrieved=max(p["retrieved"] for p in versions),
            sources=sorted({p["source"] for p in versions}),
            categories=sorted({category for p in versions for category in p["categories"]}),
        )
        if not paper_link(paper):
            paper["url"] = next((url for p in ranked if (url := paper_link(p))), "")
        result.append(paper)
    return sorted(result, key=lambda p: (p["published"], p["id"]), reverse=True)
