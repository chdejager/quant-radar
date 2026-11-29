"""Paper taxonomy, classification, and an explicit metadata-only fallback."""

import json
import re

from src.classification.llm import STRING, array, digest, obj

METHODS = ["Machine learning", "Deep learning", "Reinforcement learning", "NLP",
           "Econometrics", "Optimization", "Simulation", "Empirical asset pricing",
           "Theoretical modeling", "Other"]
ASSETS = ["Equities", "Fixed income", "FX", "Commodities", "Derivatives", "Digital assets", "Multi-asset", "Other"]


def choices(values):
    return {"type": "string", "enum": list(values)}


def schema_for(topics):
    return obj(
        primary_topic=choices(topics), secondary_topics=array(choices(topics)),
        methodologies=array(choices(METHODS)), asset_classes=array(choices(ASSETS)),
        research_question=STRING, data_types=array(STRING), summary=STRING,
        applications=array(STRING), relevance={"type": "number"},
        study_type=choices(["Empirical", "Theoretical", "Methodological", "Unclear"]),
    )


def valid_labels(result):
    primary = result["primary_topic"]
    secondary = result["secondary_topics"]
    return (0 <= result["relevance"] <= 1 and primary not in secondary
            and len(set(secondary)) == len(secondary) <= 3)


def metadata_labels(paper, topics):
    text = f'{paper["title"]} {paper["abstract"]} {" ".join(paper["categories"])}'.casefold()
    hits = {topic: sum(bool(re.search(r"\b" + re.escape(word.casefold()) + r"\b", text))
                       for word in words) for topic, words in topics.items()}
    ranked = sorted((topic for topic in hits if hits[topic]), key=hits.get, reverse=True)
    direct = any(category.startswith("q-fin.") for category in paper["categories"])
    finance_topics = set(ranked) - {"Machine Learning & AI", "Other"}
    relevant = direct or "Crossref" in paper["sources"] or bool(finance_topics)
    return {"primary_topic": ranked[0] if ranked else "Other", "secondary_topics": ranked[1:4],
            "methodologies": [], "asset_classes": [], "research_question": "", "data_types": [],
            "summary": "", "applications": [], "relevance": float(relevant), "study_type": "Unclear"}


def classification_input(paper):
    return {"title": paper["title"], "abstract": paper["abstract"][:2400],
            "source_categories": paper["categories"][:20]}


def classify(db, papers, topics, llm, options, prompt, start, end):
    if not llm.key:
        return
    schema = schema_for(topics)
    fingerprints = dict(db.execute("SELECT paper_id, fingerprint FROM classifications"))
    calls = 0
    # Process this edition's papers first, then work through the historical backlog.
    for paper in papers:
        if not llm.key or calls >= options["papers_per_run"] or not llm.remaining:
            break
        if not start <= paper["published"] <= end:
            continue
        inputs = classification_input(paper)
        fingerprint = digest(inputs, topics, schema, prompt, llm.model)
        if fingerprints.get(paper["id"]) == fingerprint:
            continue
        calls += 1
        result = llm.generate("paper_classification", prompt, inputs, schema,
                              options["classification_output_tokens"], valid_labels)
        if result:
            with db:
                db.execute("INSERT OR REPLACE INTO classifications VALUES (?,?,?)",
                           (paper["id"], fingerprint, json.dumps(result)))


def classified_papers(db, papers, topics, llm, prompt, threshold):
    stored = {row[0]: (row[1], json.loads(row[2]))
              for row in db.execute("SELECT paper_id, fingerprint, payload FROM classifications")}
    schema = schema_for(topics)
    result = []
    for paper in papers:
        inputs = classification_input(paper)
        current = stored.get(paper["id"])
        if current and current[0] == digest(inputs, topics, schema, prompt, llm.model):
            labels, mode = current[1], "LLM"
        else:
            labels, mode = metadata_labels(paper, topics), "Metadata rules"
        if labels["relevance"] >= threshold:
            result.append({**paper, **labels, "classification": mode})
    return result
