"""Build compact evidence packs and validate source references."""

from src.classification.llm import STRING, array, obj
from src.classification.papers import choices

Claim = obj(text=STRING, refs=array(STRING))
SCHEMA = obj(executive=array(Claim), highlights=array(Claim), emerging=array(Claim),
             connections=array(obj(text=STRING, refs=array(STRING), kind=choices([
                 "Directly documented", "Plausible thematic connection", "Speculative hypothesis",
             ]))),
             picks=array(obj(paper_id=STRING, reason=STRING)),
             opportunities=array(obj(question=STRING, approach=STRING, refs=array(STRING))))


def draft(llm, options, prompt, papers, news, markets, stats):
    ranked = sorted(papers, key=lambda p: (p["relevance"], bool(p["summary"]), len(p["methodologies"])),
                    reverse=True)[:24]
    eligible = {f'p{p["id"]}': p for p in ranked}
    evidence = {ref: {"title": p["title"], "url": p["url"]} for ref, p in eligible.items()}
    compact_papers = [{"id": ref, "title": p["title"], "topic": p["primary_topic"],
                       "summary": p["summary"], "abstract_excerpt": p["abstract"][:500]}
                      for ref, p in eligible.items()]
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
        if not 1 <= len(result["executive"]) <= 2 or not 3 <= len(result["opportunities"]) <= 5:
            return False
        if result["emerging"] and not stats["emerging"]:
            return False
        ids = [pick["paper_id"] for pick in result["picks"]]
        if not min(5, len(eligible)) <= len(ids) <= min(10, len(eligible)):
            return False
        if len(ids) != len(set(ids)) or not set(ids) <= eligible.keys():
            return False
        for section in ("executive", "highlights", "emerging", "opportunities", "connections"):
            for claim in result[section]:
                refs = claim["refs"]
                if not refs or not set(refs) <= evidence.keys():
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
        selected = [{"paper": eligible[pick["paper_id"]], "reason": pick["reason"]}
                    for pick in result["picks"]]
        return result, evidence, selected
    selected = [{"paper": p, "reason": ""} for p in ranked[:6]]
    return {key: [] for key in SCHEMA["properties"]}, evidence, selected
