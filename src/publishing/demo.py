"""Deterministic, explicitly synthetic examples for the offline edition."""

import json
from datetime import timedelta

import numpy as np

from src.processing.storage import Paper, now, store_paper

PROFILES = [
    ("Machine Learning & AI", "Comparing language models for earnings-call signals",
     "Researchers compare finance-tuned language models with sparse text baselines on simulated earnings calls.",
     "NLP", "Equities", "The comparison asks whether model complexity adds value after a realistic signal delay."),
    ("Market Microstructure", "When does order-book imbalance lose its signal?",
     "Researchers use a simulated limit order book to study how displayed depth affects signal life.",
     "Simulation", "Equities", "The setup ties the signal horizon to observable execution conditions."),
    ("Portfolio Construction", "Portfolio weights under uncertain transaction costs",
     "Researchers vary transaction cost estimates to see how turnover affects a constrained allocation.",
     "Optimization", "Multi-asset", "It makes trading-cost assumptions explicit in portfolio evaluation."),
    ("Asset Pricing", "A cross-sectional test of liquidity-adjusted factor returns",
     "Researchers compare factor sorts with and without a liquidity adjustment on generated equity returns.",
     "Empirical asset pricing", "Equities", "The design separates a factor’s paper return from its implementability."),
    ("Derivatives & Volatility", "A simple benchmark for short-dated volatility forecasts",
     "Researchers test several volatility signals against persistence in synthetic options data.",
     "Econometrics", "Derivatives", "A simple persistence baseline helps put more complex forecasts in context."),
    ("Macro & Markets", "How changes in rate expectations move the yield curve",
     "Researchers study how simulated policy surprises move different tenors of the Treasury curve.",
     "Econometrics", "Fixed income", "The tenor-by-tenor comparison gives the research question a measurable outcome."),
    ("Risk Modeling", "Stress testing correlated portfolio losses",
     "Researchers test how sensitive portfolio losses are to changes in cross-asset correlations.",
     "Simulation", "Multi-asset", "It connects a modeling choice to portfolio loss estimates."),
]

VARIANTS = ["A walk-forward comparison", "An event-window study", "A robustness exercise",
            "Evidence from synthetic panels", "A benchmark comparison", "A sensitivity analysis",
            "A regime-by-regime comparison", "An out-of-sample exercise"]

QUESTIONS = {
    "Machine Learning & AI": "Do language models improve earnings-call signals over sparse text baselines?",
    "Market Microstructure": "How does displayed depth affect the lifetime of an imbalance signal?",
    "Portfolio Construction": "How do uncertain trading costs change portfolio weights and turnover?",
    "Asset Pricing": "How do liquidity adjustments affect cross-sectional factor returns?",
    "Derivatives & Volatility": "Do short-dated volatility forecasts improve on persistence?",
    "Macro & Markets": "How do changes in rate expectations affect different Treasury maturities?",
    "Risk Modeling": "How sensitive are portfolio losses to changes in cross-asset correlation?",
}

DEMO_FINDINGS = {
    "Machine Learning & AI": "In the simulated transcripts, the language model's advantage shrinks after a one-day signal delay.",
    "Market Microstructure": "In the simulated order book, imbalance predicts mid-price changes for fewer updates when displayed depth is thin.",
}


def seed(db, history_start, end, sources):
    rng = np.random.default_rng(78)
    db.executescript("""
        DELETE FROM identities; DELETE FROM records; DELETE FROM classifications; DELETE FROM papers;
        DELETE FROM coverage; DELETE FROM news; DELETE FROM observations; DELETE FROM editions;
        DELETE FROM sqlite_sequence WHERE name='papers';
    """)
    labels = {}
    active_weeks = 10
    for offset in range((end - history_start).days + 1):
        day = history_start + timedelta(days=offset)
        recent = (end - day).days < 35
        n = (offset * 7 + offset // 7) % 6 if (end - day).days < active_weeks * 7 else offset % 4
        if day.weekday() >= 5:
            n = min(n, 1)
        weights = [0.34, 0.20, 0.10, 0.12, 0.10, 0.08, 0.06] if recent else [0.12, 0.13, 0.22, 0.19, 0.15, 0.12, 0.07]
        for idx in range(n):
            topic, title, summary, method, asset, reason = PROFILES[rng.choice(len(PROFILES), p=weights)]
            ident = f"{day}:{idx}"
            variant = VARIANTS[(offset + idx) % len(VARIANTS)]
            title = f"{title} · {variant} ({day:%b %d}, series {idx + 1})"
            finding = DEMO_FINDINGS.get(topic, "")
            paper = Paper("Synthetic research", ident, title, str(day), "",
                          authors=["Demo Research Group"], venue="Synthetic Working Papers",
                          abstract=" ".join(filter(None, [summary, finding])),
                          status="Published" if (offset + idx) % 3 == 0 else "Preprint",
                          categories=[topic])
            store_paper(db, paper)
            labels[title] = {"primary_topic": topic, "secondary_topics": [], "methodologies": [method],
                             "asset_classes": [asset], "research_question": QUESTIONS[topic], "data_types": ["Synthetic data"],
                             "summary": summary, "applications": [], "relevance": 1.0, "study_type": "Empirical",
                             "classification": "Synthetic labels", "reason": reason, "demo_finding": finding}
    db.executemany("INSERT INTO coverage VALUES (?,?,?,?,?,?)",
                   [(source, scope, str(history_start), str(end), "complete", now())
                    for source, scope in sources.items()])
    for series, base in {"SP500": 6030, "NASDAQCOM": 19140, "VIXCLS": 16.8, "DGS10": 4.32,
                         "DFF": 3.65, "CBBTCUSD": 70720}.items():
        for offset in range(70):
            observed = end - timedelta(days=offset)
            if observed.weekday() > 4 and series not in ("DFF", "CBBTCUSD"):
                continue
            value = base * (1 + 0.008 * np.sin(offset / 3) - offset / 5000)
            db.execute("INSERT INTO observations VALUES (?,?,?,?)", (series, str(observed), float(value), now()))
    for week in range(3):
        for i, (title, topic) in enumerate([
            ("Policy committee releases an illustrative statement on the rate outlook", "Monetary policy"),
            ("Exchange proposes a change to closing-auction disclosures", "Market structure"),
            ("Illustrative consultation opens on reporting for digital assets", "Digital assets"),
        ]):
            day = end - timedelta(days=7 * week + i + 2)
            item = {"title": title, "source": "Synthetic news", "published": str(day), "url": "",
                    "timestamp": f"{day}T10:00:00+00:00", "retrieved": now(), "tags": [topic]}
            db.execute("INSERT INTO news VALUES (?,?,?)", (f"{day}:{i}", str(day), json.dumps(item)))
    db.commit()
    return labels


def briefing(papers, news, stats):
    evidence = {"stats": {"title": "Edition research statistics", "url": "#activity"}}
    selected = []
    used = set()
    for paper in papers:
        topic = paper["primary_topic"]
        if topic in used:
            continue
        used.add(topic)
        selected.append({"paper": paper, "reason": paper["reason"], "finding": paper["demo_finding"]})
    research = next((p for p in papers if p["primary_topic"] == "Market Microstructure"), None)
    connections = []
    if research and len(news) >= 2:
        evidence["p"] = {"title": research["title"], "url": ""}
        evidence["n"] = {"title": news[1]["title"], "url": ""}
        connections = [{"text": "The illustrative auction proposal and the order-book study both raise a question about how much information traders can infer from displayed liquidity near the close.",
                        "kind": "Plausible thematic connection", "refs": ["p", "n"]}]
    executive = []
    for item in selected[:4]:
        paper = item["paper"]
        ref = f'p{paper["id"]}'
        evidence[ref] = {"title": paper["title"], "url": "", "kind": "paper"}
        executive.append({"label": paper["primary_topic"], "text": paper["summary"], "refs": [ref]})
    result = {
        "executive": executive,
        "highlights": [{"text": "The sample includes work on testing text signals against simple baselines, varying execution assumptions and measuring how rate surprises can travel along the yield curve.",
                        "refs": ["stats"]}],
        "emerging": ([{"text": f'{stats["emerging"][0]["topic"]} registered the largest qualifying share increase in these synthetic windows.',
                       "refs": ["stats"]}] if stats["emerging"] else []),
        "connections": connections,
        "picks": [],
        "opportunities": [
            {"question": "Does displayed depth change how long an imbalance signal lasts?",
             "approach": "Group public exchange order-book snapshots by displayed depth and compare signed mid-price changes at several horizons.", "refs": ["stats"]},
            {"question": "How sensitive are rate responses to the choice of event window?",
             "approach": "Align Federal Reserve announcement dates with FRED yield series. Compare fixed one- and three-day windows across maturities.", "refs": ["stats"]},
            {"question": "Do simpler text models preserve rankings when publication is delayed?",
             "approach": "Use timestamped SEC filings to compare a sparse text model and a fixed embedding model in a walk-forward design with explicit release lags.", "refs": ["stats"]},
        ],
    }
    return result, evidence, selected
