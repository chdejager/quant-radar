from src.processing.storage import Paper, arxiv_key, connect, papers, store_paper


def test_preprint_and_published_versions_are_linked():
    with connect(None) as db:
        store_paper(db, Paper("arXiv", "2412.01234", "Forecasting Volatility!",
                              "2025-01-02", "https://arxiv.org/abs/2412.01234v3",
                              abstract="Author abstract", status="Preprint"))
        store_paper(db, Paper("Crossref", "10.1000/x", "Forecasting volatility",
                              "2025-05-20", "https://doi.org/10.1000/x",
                              doi="https://doi.org/10.1000/X", venue="Journal"))
        store_paper(db, Paper("OpenAlex", "W42", "Revised title", "2025-05-20",
                              "https://openalex.org/W42", doi="doi:10.1000/x"))
        paper, = papers(db)
        assert paper["published"] == "2025-01-02"
        assert paper["status"] == "Published"
        assert paper["venue"] == "Journal"
        assert paper["abstract"] == "Author abstract"
        assert paper["sources"] == ["Crossref", "OpenAlex", "arXiv"]
        assert arxiv_key("arXiv:hep-th/9901001v2") == "hep-th/9901001"


def test_explicit_relationship_merges_previous_identities_and_scopes():
    with connect(None) as db:
        preprint = Paper("arXiv", "a", "Earlier name", "2025-01-02", "https://arxiv.org/abs/2501.01234",
                         doi="10.1/preprint", status="Preprint")
        article = Paper("Crossref", "b", "Later name", "2025-03-02", "https://doi.org/10.1/article",
                        doi="10.1/article")
        store_paper(db, preprint, "original")
        store_paper(db, article, "current")
        assert len(papers(db)) == 2
        article.related_dois = ["10.1/preprint"]
        store_paper(db, article, "current")
        combined, = papers(db)
        scoped, = papers(db, {"Crossref": "current"})
        assert combined["id"] == scoped["id"]
        assert combined["published"] == "2025-01-02"
        assert scoped["published"] == "2025-03-02"
        assert not papers(db, {"arXiv": "changed"})


def test_invalid_metadata_is_rejected():
    with connect(None) as db:
        assert not store_paper(db, Paper("Source", "id", "Research", "2025", "https://example.org"))
        assert not store_paper(db, Paper("Source", "id", "Research", "2025-01-01", "javascript:alert(1)"))
        assert not papers(db)
