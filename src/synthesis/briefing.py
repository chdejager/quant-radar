"""Build compact evidence packs and validate source references."""

import logging
from collections import Counter

from src.classification.llm import STRING, array, obj
from src.classification.papers import choices
from src.processing.storage import paper_link

LOG = logging.getLogger(__name__)

Claim = obj(text=STRING, refs=array(STRING))
SCHEMA = obj(executive=array(obj(label=STRING, text=STRING, refs=array(STRING))),
             highlights=array(Claim), emerging=array(Claim),
             connections=array(obj(text=STRING, refs=array(STRING), kind=choices([
                 "Directly documented", "Plausible thematic connection", "Speculative hypothesis",
             ]))),
             picks=array(obj(paper_id=STRING, question=STRING, finding=STRING,
                             finding_evidence=STRING, reason=STRING)),
             opportunities=array(obj(question=STRING, approach=STRING, refs=array(STRING))))


def draft(llm, options, prompt, papers, news, markets, stats):
    ranked = sorted(papers, key=lambda p: (p["relevance"], bool(p["summary"]), len(p["methodologies"])),
                    reverse=True)[:24]
    eligible = {f'p{p["id"]}': p for p in ranked}
    evidence = {ref: {"title": p["title"], "url": paper_link(p), "kind": "paper"}
                for ref, p in eligible.items()}
    compact_papers = [{"id": ref, "title": p["title"], "topic": p["primary_topic"],
                       "question": p.get("research_question", ""), "summary": p["summary"],
                       "abstract_excerpt": p["abstract"][:1600]}
                      for ref, p in eligible.items()]
    abstracts = {paper["id"]: paper["abstract_excerpt"] for paper in compact_papers}
    compact_news = []
    for index, item in enumerate(news[:8]):
        ref = f"n{index}"
        evidence[ref] = {"title": item["title"], "url": item["url"]}
        compact_news.append({"id": ref, "title": item["title"], "date": item["published"]})
    compact_markets = []
    for item in markets:
        if item["state"] != "Available":
            continue
        ref = f'm{item["series"]}'
        evidence[ref] = {"title": item["name"], "url": item["url"]}
        compact_markets.append({"id": ref, **{key: item[key] for key in (
            "name", "value", "unit", "week", "month", "change_unit", "observed")}})
    evidence["stats"] = {"title": "Research activity and topic statistics", "url": "#activity"}
    inputs = {"papers": compact_papers, "news": compact_news, "markets": compact_markets,
              "stats": {"id": "stats", "count": len(papers), "emerging": stats["emerging"][:5]}}

    def validate(result):
        themes = result["executive"]
        labels = [item["label"].strip().casefold() for item in themes]
        if (not min(3, len(eligible)) <= len(themes) <= 5
                or not all(labels) or len(labels) != len(set(labels))
                or not 3 <= len(result["opportunities"]) <= 5):
            LOG.warning("Briefing did not meet the theme or research-opportunity counts")
            return False
        if result["emerging"] and not stats["emerging"]:
            return False
        ids = [pick["paper_id"] for pick in result["picks"]]
        if not min(5, len(eligible)) <= len(ids) <= min(10, len(eligible)):
            LOG.warning("Briefing did not select the required number of papers")
            return False
        if len(ids) != len(set(ids)) or not set(ids) <= eligible.keys():
            return False
        for pick in result["picks"]:
            if not pick["reason"].strip():
                return False
        for section in ("executive", "highlights", "emerging", "opportunities", "connections"):
            for claim in result[section]:
                refs = claim["refs"]
                if not refs or not set(refs) <= evidence.keys():
                    LOG.warning("Briefing has missing or invalid citations in %s", section)
                    return False
                if section == "executive" and (not claim["text"].strip() or not set(refs) & eligible.keys()):
                    return False
                if section == "emerging" and "stats" not in refs:
                    return False
                if section == "connections" and (
                    not any(ref.startswith("p") for ref in refs)
                    or not any(ref.startswith(("n", "m")) for ref in refs)
                ):
                    return False
        return True

    result = None
    if ranked and llm.key:
        result = llm.generate("weekly_briefing", prompt, inputs, SCHEMA,
                              options["briefing_output_tokens"], validate)
    if result:
        selected = []
        unsupported = 0
        for pick in result["picks"]:
            paper_id = pick["paper_id"]
            excerpt = " ".join(pick["finding_evidence"].split())
            abstract = " ".join(abstracts[paper_id].split())
            finding = pick["finding"].strip() if excerpt and excerpt in abstract else ""
            unsupported += bool(pick["finding"].strip() and not finding)
            selected.append({"paper": eligible[paper_id], "reason": pick["reason"],
                             "question": pick["question"], "finding": finding})
        if unsupported:
            LOG.warning("Omitted %d findings without matching abstract excerpts", unsupported)
        result = {**result, "picks": [
            {**pick, "finding": item["finding"],
             "finding_evidence": pick["finding_evidence"] if item["finding"] else ""}
            for pick, item in zip(result["picks"], selected)
        ]}
        return result, evidence, selected
    selected = [{"paper": p, "reason": next(iter(p.get("applications", [])), "")} for p in ranked[:6]]
    fallback = {key: [] for key in SCHEMA["properties"]}
    counts = Counter(paper["primary_topic"] for paper in papers if paper["primary_topic"] != "Other")
    fallback["executive"] = [
        {"label": topic, "text": f"{count} {'paper' if count == 1 else 'papers'} on this topic.",
         "refs": ["stats"]}
        for topic, count in counts.most_common(5)
    ]
    return fallback, evidence, selected
