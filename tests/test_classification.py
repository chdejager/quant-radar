import json
from unittest.mock import Mock

import pytest
from jsonschema import Draft202012Validator

from src.classification.llm import LLM
from src.classification.papers import schema_for, valid_labels
from src.processing.storage import connect

TOPICS = ["Asset Pricing", "Other"]
VALID = {
    "primary_topic": "Asset Pricing", "secondary_topics": ["Other"], "methodologies": ["Econometrics"],
    "asset_classes": ["Equities"], "study_type": "Empirical", "relevance": 0.9,
    "research_question": "How do returns vary?", "data_types": ["Returns"], "summary": "Studies returns.",
    "applications": [],
}


@pytest.mark.parametrize(("field", "value"), [
    ("primary_topic", ["Other"]), ("primary_topic", "Unlisted"), ("secondary_topics", ["Asset Pricing"]),
    ("secondary_topics", ["Other", "Other"]), ("relevance", 1.5), ("asset_classes", ["Unlisted"]),
])
def test_invalid_classification_is_rejected(field, value):
    result = VALID | {field: value}
    assert not (Draft202012Validator(schema_for(TOPICS)).is_valid(result) and valid_labels(result))


def test_valid_response_is_cached_and_budget_is_reserved(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    with connect(None) as db:
        model = LLM(db, {"model": "test-model", "max_run_tokens": 10000}, enabled=True)
        response = Mock(ok=True)
        response.json.return_value = {"status": "completed", "usage": {
            "input_tokens": 70, "input_tokens_details": {"cached_tokens": 20}, "output_tokens": 35,
        }, "output": [
            {"type": "message", "content": [{"type": "output_text", "text": json.dumps(VALID)}]},
        ]}
        model.session.post = Mock(return_value=response)
        args = ("labels", "Classify", {"title": "A paper"}, schema_for(TOPICS), 400, valid_labels)
        assert model.generate(*args) == VALID
        assert model.remaining < 10000
        model.remaining = 0
        assert model.generate(*args) == VALID
        assert model.generate("different", *args[1:]) is None
        model.session.post.assert_called_once()
        assert model.usage == {"requests": 1, "reported": 1, "input": 70, "cached": 20, "output": 35}
        assert model.session.post.call_args.kwargs["json"]["store"] is False


def test_cost_limit_blocks_unaffordable_response(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "test")
    monkeypatch.delenv("OPENAI_MODEL", raising=False)
    with connect(None) as db:
        model = LLM(db, {"model": "gpt-5.4-mini", "max_run_tokens": 10000,
                         "max_run_cost_usd": 0.000001}, enabled=True)
        model.session.post = Mock()
        assert model.generate("labels", "Classify", {}, schema_for(TOPICS), 400) is None
        model.session.post.assert_not_called()


@pytest.mark.parametrize("finding_evidence, expected_finding", [
    ("Spreads narrowed at lower depth.", ""),
    ("Spreads widened at lower depth.", "The authors report wider spreads at lower depth."),
])
def test_briefing_refuses_invented_sources_and_findings(finding_evidence, expected_finding):
    from src.synthesis.briefing import draft

    papers = [{"id": 4, "title": "An order-book study", "url": "https://example.org/paper",
               "primary_topic": "Market Microstructure", "summary": "", "abstract": "Spreads widened at lower depth.",
               "relevance": 1.0, "methodologies": []}]
    result = {
        "executive": [{"label": "Order books", "text": "Research summary", "refs": ["missing"]}],
        "highlights": [], "emerging": [], "connections": [],
        "picks": [{"paper_id": "p4", "question": "Does depth affect spreads?",
                   "finding": "The authors report wider spreads at lower depth.",
                   "finding_evidence": finding_evidence, "reason": "Compares depth and spread."}],
        "opportunities": [{"question": "Question?", "approach": "Compare data.", "refs": ["p4"]}] * 3,
    }

    def respond(name, prompt, inputs, schema, output_tokens, validate):
        assert Draft202012Validator(schema).is_valid(result)
        assert not validate(result)
        result["executive"][0]["refs"] = ["p4"]
        assert validate(result)
        return result

    llm = Mock(key="test", generate=respond)
    report, evidence, selected = draft(llm, {"briefing_output_tokens": 3000}, "Prompt", papers, [], [], {"emerging": []})
    assert report["executive"][0]["refs"] == ["p4"]
    assert evidence["p4"]["url"] == "https://example.org/paper"
    assert selected[0]["paper"] == papers[0]
    assert selected[0]["finding"] == expected_finding
    assert report["picks"][0]["finding"] == expected_finding
