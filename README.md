# QuantRadar

QuantRadar is an automated weekly publication on quantitative finance research. It collects paper metadata and public market context, tracks publication trends, and publishes a source-linked briefing and searchable research library. The site is static HTML, with interactive Plotly charts and edition archives.

## Run locally

Use Python 3.12 on macOS or Linux.

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python main.py --demo
python -m http.server 8000 --bind 127.0.0.1 --directory dist-demo
```

Open [localhost:8000](http://127.0.0.1:8000). The demo creates three labeled synthetic editions in memory. It uses no credentials, live sources, or SQLite files on disk. Stop the server with Ctrl+C.

To collect real metadata, copy `.env.example` to `.env` and add the credentials you want to use. The live build writes to `dist/` by default. Serve that directory to preview the live site.

```sh
cp .env.example .env
python main.py --dry-run
python main.py --no-llm
python main.py
```

The reporting period is the last completed Monday–Sunday week in UTC. The initial live collection window defaults to 183 days. Use `--start` for an inclusive backfill date and `--end` for a specific completed Sunday. Use `--db` and `--output` to keep independent runs apart.

```sh
python main.py --start 2025-06-01 --end 2025-11-23 --no-llm
python main.py --stage research
python main.py --stage context
python main.py --stage classify
python main.py --stage analyze
python main.py --stage synthesize
python main.py --stage publish
```

Each stage uses the same database. Research and context collect independently. Classification uses stored papers. Analysis emits JSON to stdout for the requested horizon. Synthesis stores an edition snapshot, and publishing renders the newest snapshot and archive. `--dry-run` displays the configuration without writing files or making requests. `--no-llm` skips OpenAI requests and keeps current cached classifications eligible.

## Credentials

| Variable | Purpose |
| --- | --- |
| `OPENAI_API_KEY` | Enables structured classification and weekly AI synthesis. With no key, the site uses labeled metadata rules and omits generated commentary. |
| `OPENAI_MODEL` | Optional model override. Choose a model that supports Structured Outputs in the Responses API. |
| `OPENALEX_API_KEY` | Free account key for paginated works results. Anonymous queries are limited to the first page per date slice and search, and truncation is disclosed. |
| `FRED_API_KEY` | Enables numeric market observations from the FRED API. |
| `CONTACT_EMAIL` | Identifies the client to the SEC and enables polite Crossref requests. Use a monitored address. |
| `QR_STATE_KEY` | Required only in GitHub Actions to encrypt and restore publication state. |

Obtain keys from the providers’ account pages. [OpenAI API keys](https://platform.openai.com/api-keys), [OpenAlex authentication](https://help.openalex.org/api/authentication/), [FRED API keys](https://fred.stlouisfed.org/docs/api/api_key.html).

## Pipeline and sources

- **Research.** arXiv supplies quantitative finance and adjacent papers through its Atom API. The first pass filters submission dates, and incremental passes scan recent modification timestamps. OpenAlex uses small publication-date slices with an overlap to catch delayed indexing. Enable `paid_sync` in the OpenAlex settings only if the account supports update-date filters. Crossref queries selected finance journals by publication date, then index date on incremental runs. [arXiv API](https://info.arxiv.org/help/api/user-manual.html), [OpenAlex filters](https://help.openalex.org/api/filtering/), [Crossref filters](https://www.crossref.org/documentation/retrieve-metadata/rest-api/rest-api-filters/).
- **Storage and classification.** SQLite keeps source records, coverage intervals, short-lived HTTP cache entries, LLM outputs, market observations, news and edition snapshots. DOI, unversioned arXiv IDs, title matches and explicit Crossref relations join versions. The latest published-version metadata is preferred when available, and the earliest observed date determines the period. Structured Outputs are schema-validated and cached by their inputs, model, prompt and schema. [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs).
- **Analytics.** pandas groups counts by UTC week and calendar month. Topic share uses one primary label per relevant paper. NumPy computes four-week rolling averages. The emerging-topic test compares the latest four weeks against the preceding four. Both windows must meet the configured total and per-topic count thresholds, share coverage scope, and use a consistent classification method. Incomplete periods and changes in configured coverage are disclosed.
- **Market context.** The Federal Reserve, SEC and BIS supply public release headlines. FRED supplies Treasury yield and effective federal funds rate data. S&P 500, Nasdaq Composite, VIX and Bitcoin appear as links by default because those feeds carry third-party rights notices. Enable numeric publication for a series only with appropriate permission. Weekly and monthly differences use observations available as of their respective cutoffs, with a seven-calendar-day stale threshold. [Federal Reserve feeds](https://www.federalreserve.gov/feeds/feeds.htm), [SEC newsroom](https://www.sec.gov/newsroom), [BIS releases](https://www.bis.org/press/index.htm), [FRED observations](https://fred.stlouisfed.org/docs/api/fred/series_observations.html).
- **Synthesis and publishing.** The weekly model receives a bounded set of paper metadata, news titles, observations and computed statistics. It cites evidence IDs that resolve to collected links or edition statistics. Jinja2 writes the static site, including previous edition snapshots, with locally bundled Plotly. Each render completes in a staging directory before replacing the generated output. A period with no relevant papers leaves the previous publication intact.

## GitHub Pages deployment

1. Commit the project and push it to the default branch of the GitHub repository.
2. In **Settings → Pages**, select **GitHub Actions** under **Build and deployment → Source**. The repository or organization must permit Actions and Pages.
3. Generate a long random value with `openssl rand -hex 32`. Store it securely and add it as the repository Actions secret `QR_STATE_KEY`. Add the desired API credentials and contact address as Actions secrets. Set `OPENAI_MODEL` as a repository Actions variable if you want an override.
4. In **Actions → Publish QuantRadar**, select **Run workflow** on the default branch. The job can run without OpenAI, or use the **Skip OpenAI calls** input. GitHub reports the published URL on the `github-pages` environment. [GitHub Pages custom workflows](https://docs.github.com/en/pages/getting-started-with-github-pages/using-custom-workflows-with-github-pages).

The workflow runs on Mondays at 15:27 UTC (9:27 a.m. Central Standard Time or 10:27 a.m. Central Daylight Time). Edit the cron in `.github/workflows/publish.yml` to change it. GitHub can delay scheduled runs.

Each successful build encrypts its SQLite snapshot with GnuPG and commits it to the dedicated `quantradar-state` branch. Subsequent runs serialize through workflow concurrency, restore that state, and update it before Pages deployment. The snapshot keeps LLM caches and omits short-lived HTTP responses. Branch rules must permit the Actions token to push to that branch. A missing state branch is treated as first run. An existing branch with bad ciphertext, the wrong key, or a corrupt database fails the run and preserves the deployment. Back up the encryption key and branch. Key rotation requires re-encrypting the latest snapshot with the new key. Git retains older encrypted snapshots, so repository storage grows as editions accumulate. GitHub Pages receives only the rendered site and static assets.

## Configuration

| Path | Contents |
| --- | --- |
| `config/settings.yaml` | History horizon, classification threshold, count thresholds, library cap, and LLM limits. |
| `config/topics.yaml` | Primary and secondary topic labels with keyword phrases for metadata fallback. Keep `Other` as a fallback. |
| `config/sources.yaml` | Enabled sources, arXiv scope, OpenAlex queries, Crossref journals, feeds, and FRED series. |
| `src/ingestion/` and `src/processing/` | API adapters, HTTP cache, SQLite schema, identity normalization. |
| `src/classification/`, `src/analytics/`, `src/synthesis/` | Structured classification, coverage-aware statistics, evidence and briefing validation. |
| `src/publishing/`, `templates/`, `static/` | Demo fixtures, chart generation, templates, styling, and library controls. |
| `prompts/` and `tests/` | Model instructions and offline tests. |

To add a research source, implement a `fetch(client, config, start, end, incremental)` generator that yields normalized `Paper` records. Register it in `src/ingestion/research.py` and add its settings to `config/sources.yaml`. Raise `SourceError` for incomplete retrieval so that the historical comparison code can disclose the gap. Use public endpoints, source terms and provider-specific paging or rate limits.

Edit the topic mapping and keyword phrases together. A taxonomy, prompt or model change invalidates current classifications for the affected inputs. New runs reclassify within the configured cap. Archived editions retain their saved results.

Run the tests with `python -m pytest -q`.

## Operating costs and limitations

The demo and a metadata-only run make zero OpenAI calls. The default OpenAI setting caps classification attempts at 200 papers and reserves an estimated 1.1 million tokens across classification and synthesis. The reservation uses input bytes, schema overhead and maximum output tokens and allocates one-quarter of the allowance to the briefing in a full run. At the documented GPT-5.4 mini rate of $0.75 per million input tokens and $4.50 per million output tokens, budgeting the full reservation as input plus every configured output allowance gives a conservative planning estimate of about $1.34 per run or $5.80 per average month. Actual usage depends on the backlog and cache hits. This is an application estimate. Verify current model rates, provider account limits and GitHub plan quotas before enabling a schedule. [GPT-5.4 mini pricing](https://developers.openai.com/api/docs/models/gpt-5.4-mini).

- Source scopes are a sample. Search terms, journal selection, cross-listing, language, geography, publication lag and API truncation influence counts. The free OpenAlex path can miss updates to older works. Recent weeks can change as publishers index records.
- Identical normalized titles can link unrelated papers. Renamed preprints can remain unlinked if a source supplies no shared identifiers or relation. Classification may be weak when abstracts are missing or the context extends beyond the title and abstract. Metadata rules omit methodology and asset-class labels.
- A dated coverage interval means the configured query completed within provider limits. It cannot measure the source’s underlying completeness. Mixed classification methods and incomplete coverage suppress emerging-topic comparisons.
- The newsroom view shows recent feed entries rather than a historical news archive. A historical rebuild may have sparse market or news context.
- Citation validation confirms that cited IDs exist and enforces evidence types for connections. The model can still misunderstand a source. Read the source material to verify substantive claims.
- The library includes the most recent 3,000 relevant papers by default, with client-side pagination. Archives preserve their data and briefing text, while template updates change how older editions are displayed.
