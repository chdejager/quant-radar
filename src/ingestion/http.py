"""Shared HTTP cache, host pacing and bounded retries for public providers."""

import hashlib
import json
import logging
import time
from urllib.parse import urlsplit

import requests
from urllib3.exceptions import InvalidHeader
from urllib3.util.retry import Retry


class SourceError(Exception):
    pass


class Client:
    def __init__(self, db, contact):
        self.db = db
        self.contact = contact
        self.session = requests.Session()
        self.session.headers["User-Agent"] = f"QuantRadar/0.1 ({contact})" if contact else "QuantRadar/0.1"
        self.last_request = {}

    def get(self, url, params=None, delay=1, ttl=3600):
        host = urlsplit(url).hostname
        key = hashlib.sha256(json.dumps([url, params], sort_keys=True).encode()).hexdigest()
        cached = self.db.execute("SELECT fetched, body FROM fetches WHERE cache_key=?", (key,)).fetchone()
        if cached and time.time() - cached[0] < ttl:
            return cached[1]
        wait = 0
        for attempt in range(3):
            time.sleep(max(wait, delay - (time.monotonic() - self.last_request.get(host, 0))))
            wait = 2 ** attempt
            try:
                response = self.session.get(url, params=params, timeout=(10, 40))
                if response.ok:
                    body = response.content
                    self.db.execute("INSERT OR REPLACE INTO fetches VALUES (?,?,?)", (key, time.time(), body))
                    return body
                reason = f"{host} returned HTTP {response.status_code}"
                if response.status_code not in (429, 500, 502, 503, 504):
                    break
                try:
                    wait = max(wait, Retry().get_retry_after(response.raw) or 0)
                except InvalidHeader:
                    pass
                if wait > 30:
                    break
            except requests.RequestException as exc:
                reason = f"{host} request failed ({type(exc).__name__})"
            finally:
                self.last_request[host] = time.monotonic()
        raise SourceError(reason)

    def json(self, url, params=None, **kwargs):
        try:
            return json.loads(self.get(url, params, **kwargs))
        except ValueError:
            raise SourceError(f"{urlsplit(url).hostname} returned invalid JSON") from None

    def prune(self):
        deleted = self.db.execute("DELETE FROM fetches WHERE fetched < ?", (time.time() - 7 * 86400,))
        logging.debug("Removed %d expired cache entries", deleted.rowcount)
