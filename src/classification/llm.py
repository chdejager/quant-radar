"""Validated Responses API calls with a shared per-run reservation budget."""

import hashlib
import json
import logging
import os

import requests
from jsonschema import Draft202012Validator


def digest(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def obj(**fields):
    return {"type": "object", "properties": fields, "required": list(fields),
            "additionalProperties": False}


STRING = {"type": "string"}


def array(items):
    return {"type": "array", "items": items}


class LLM:
    def __init__(self, db, config, enabled):
        self.db = db
        self.key = os.getenv("OPENAI_API_KEY") if enabled else None
        self.model = os.getenv("OPENAI_MODEL") or config["model"]
        self.remaining = config["max_run_tokens"]
        self.session = requests.Session()
        self.consecutive_failures = 0

    def failed(self, stop=False):
        self.consecutive_failures += 1
        if stop or self.consecutive_failures >= 3:
            logging.warning("OpenAI calls disabled for the remainder of this run")
            self.key = None
        return None

    def generate(self, name, prompt, inputs, schema, output_tokens, semantic_check=None):
        if not self.key:
            return None
        content = json.dumps(inputs, ensure_ascii=False, sort_keys=True)
        payload = {
            "model": self.model, "instructions": prompt, "input": content, "store": False,
            "max_output_tokens": output_tokens,
            "text": {"format": {"type": "json_schema", "name": name, "strict": True, "schema": schema}},
        }
        key = digest(payload)
        row = self.db.execute("SELECT payload FROM llm_cache WHERE cache_key=?", (key,)).fetchone()
        if row:
            result = json.loads(row[0])
            if semantic_check is None or semantic_check(result):
                return result
        reservation = len(json.dumps(payload, ensure_ascii=False).encode()) + output_tokens + 512
        if reservation > self.remaining:
            logging.info("Token allowance prevents the next %s call", name)
            return None
        self.remaining -= reservation
        try:
            response = self.session.post("https://api.openai.com/v1/responses", json=payload,
                                         headers={"Authorization": f"Bearer {self.key}"},
                                         timeout=(10, 90))
            if not response.ok:
                logging.warning("OpenAI %s returned HTTP %d", name, response.status_code)
                return self.failed(stop=response.status_code in (401, 403, 429))
            body = response.json()
            if body.get("status") != "completed":
                logging.warning("OpenAI %s did not complete", name)
                return self.failed()
            texts = [part["text"] for item in body["output"] if item["type"] == "message"
                     for part in item["content"] if part["type"] == "output_text"]
            result = json.loads("".join(texts))
            if not Draft202012Validator(schema).is_valid(result) or (
                semantic_check is not None and not semantic_check(result)
            ):
                logging.warning("OpenAI %s failed output validation", name)
                return self.failed()
        except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
            logging.warning("OpenAI %s failed (%s)", name, type(exc).__name__)
            return self.failed()
        self.consecutive_failures = 0
        self.db.execute("INSERT OR REPLACE INTO llm_cache VALUES (?,?)", (key, json.dumps(result)))
        self.db.commit()
        return result
