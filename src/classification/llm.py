"""Validated Responses API calls with a shared per-run reservation budget."""

import hashlib
import json
import logging
import os
from collections import Counter

import requests
from jsonschema import Draft202012Validator


def digest(*parts):
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def obj(**fields):
    return {"type": "object", "properties": fields, "required": list(fields),
            "additionalProperties": False}


STRING = {"type": "string"}
TEXT_PRICES = {"gpt-5.4-mini": (0.75, 0.075, 4.50), "gpt-5.4-mini-2026-03-17": (0.75, 0.075, 4.50)}


def array(items):
    return {"type": "array", "items": items}


class LLM:
    def __init__(self, db, config, enabled):
        self.db = db
        self.key = os.getenv("OPENAI_API_KEY") if enabled else None
        self.model = os.getenv("OPENAI_MODEL") or config["model"]
        self.remaining = config["max_run_tokens"]
        self.cost_limit = config.get("max_run_cost_usd")
        self.prices = TEXT_PRICES.get(self.model)
        if self.key and self.cost_limit is not None and not self.prices:
            raise ValueError("An estimated cost limit requires a model with configured prices.")
        self.reserved_cost = 0.0
        self.usage = Counter()
        self.session = requests.Session()
        self.consecutive_failures = 0

    def report_usage(self):
        if not self.usage["requests"]:
            return
        usage = self.usage
        logging.info("OpenAI usage: %d requests, %d input tokens (%d cached), %d output tokens",
                     usage["requests"], usage["input"], usage["cached"], usage["output"])
        if self.prices:
            normal, cached, output = self.prices
            cost = ((usage["input"] - usage["cached"]) * normal + usage["cached"] * cached
                    + usage["output"] * output) / 1_000_000
            logging.info("OpenAI estimated cost from reported usage: $%.5f", cost)
        if usage["requests"] > usage["reported"]:
            logging.info("%d OpenAI requests returned no token usage",
                         usage["requests"] - usage["reported"])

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
        input_reservation = len(json.dumps(payload, ensure_ascii=False).encode()) + 512
        reservation = input_reservation + output_tokens
        if reservation > self.remaining:
            logging.info("Token allowance prevents the next %s call", name)
            return None
        if self.cost_limit is not None:
            estimated = (input_reservation * self.prices[0] + output_tokens * self.prices[2]) / 1_000_000
            if self.reserved_cost + estimated > self.cost_limit:
                logging.info("Estimated cost allowance prevents the next %s call", name)
                return None
            self.reserved_cost += estimated
        self.remaining -= reservation
        self.usage["requests"] += 1
        try:
            response = self.session.post("https://api.openai.com/v1/responses", json=payload,
                                         headers={"Authorization": f"Bearer {self.key}"},
                                         timeout=(10, 90))
            if not response.ok:
                logging.warning("OpenAI %s returned HTTP %d", name, response.status_code)
                return self.failed(stop=response.status_code in (401, 403, 429))
            body = response.json()
            usage = body.get("usage")
            if usage:
                self.usage["reported"] += 1
                self.usage["input"] += usage.get("input_tokens", 0)
                self.usage["cached"] += (usage.get("input_tokens_details") or {}).get("cached_tokens", 0)
                self.usage["output"] += usage.get("output_tokens", 0)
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
