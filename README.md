# Mutual Fund FAQ Assistant

> **Facts-only. No investment advice.**

A small retrieval-augmented (RAG) app that answers factual questions about five HDFC mutual fund schemes, such as their expense ratio, exit load or minimum SIP. Every reply has at most three sentences, one source link and the date the source was last checked. It declines to give advice, compare funds or quote returns.

```text
> What is the exit load of HDFC Small Cap Fund?

HDFC Small Cap Fund Direct Growth has an exit load of 1% if redeemed within 1 year.

Source: https://groww.in/mutual-funds/hdfc-small-cap-fund-direct-growth
Last updated from sources: 27 Dec 2026
```

## Setup

You need **Python 3.12**, Git, and an internet connection for the first run. A free [Groq API key](https://console.groq.com/keys) is optional.

**1. Get the code**

```bash
git clone https://github.com/bhavana-reddy10/Groww_RAG_M2.git
cd Groww_RAG_M2
```

**2. Create a virtual environment and install the packages**

Windows (PowerShell):

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

macOS or Linux:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

If PowerShell blocks the activation script, run `Set-ExecutionPolicy -Scope Process RemoteSigned` and try again.

**3. Add your settings**

Copy `.env.example` to `.env` (`Copy-Item .env.example .env` in PowerShell, `cp .env.example .env` elsewhere), then fill it in:

| Variable | Purpose | If left empty |
|---|---|---|
| `GROQ_API_KEY` | Lets the LLM write answers and interpret unclear questions | Clear questions still get fixed sentences built from the stored facts. Unclear ones get a request to rephrase. |
| `APP_PASSCODE` | Visitors must enter it to use the app | The app is open to anyone who can reach it. Fine on your own computer; for a public address, use at least 12 random characters. |

`.env` is ignored by Git. Never commit it.

## Run

Run these from the project folder, with the virtual environment active.

```bash
streamlit run app.py
```

The app opens at http://localhost:8501. The search index is included in the repository, so there is nothing to build. The first start downloads the embedding model and can take a minute.

To ask from the terminal instead:

```bash
python -m src.pipeline "What is the exit load of HDFC Small Cap Fund?"
python -m src.pipeline --debug    # ask several, and see the chunks and checks behind each answer
```

## What it covers

**AMC:** HDFC. **Schemes**, Direct plan and Growth option only:

- [HDFC Mid Cap Fund](https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth)
- [HDFC Small Cap Fund](https://groww.in/mutual-funds/hdfc-small-cap-fund-direct-growth)
- [HDFC Large Cap Fund](https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth)
- [HDFC Silver ETF FoF](https://groww.in/mutual-funds/hdfc-silver-etf-fof-direct-growth)
- [HDFC Multi Cap Fund](https://groww.in/mutual-funds/hdfc-multi-cap-fund-direct-growth)

**Facts:** expense ratio, exit load, minimum investment, riskometer level, benchmark, NAV, fund size, tax and fund managers.

| Question | Reply |
|---|---|
| A fact about one scheme | The fact, with a link to the scheme's Groww page |
| "Should I invest?" | A polite refusal, with a link to SEBI's investor site |
| Returns or performance | A link to HDFC's official factsheets, with no figures |
| No scheme named, or several | A request to name one scheme |
| Contains personal details, such as a PAN or phone number | Discarded before it is logged or sent to the LLM |

> **About the source:** all scheme facts come from Groww's public pages, not from HDFC, AMFI or SEBI. The project brief asked for official sources only; using Groww is a deliberate exception. Check important figures with the fund house.

## How it works

```mermaid
flowchart LR
    subgraph Build["Build the index"]
        A[Groww pages] --> B[Parse and validate] --> C[One chunk per<br/>scheme and topic] --> D[(Search index)]
    end
    subgraph Ask["Answer a question"]
        Q[Question] --> P[Personal data<br/>check] --> I[Intent and<br/>scheme] --> R[Retrieve<br/>top 3 chunks] --> L[LLM draft] --> V[Check the draft] --> O[Answer, link<br/>and date]
        I -->|advice, performance,<br/>unclear| F[Fixed reply]
    end
    D -.-> R
```

- **Retrieval** searches only the named scheme's chunks, because the same fact reads almost identically across funds. It combines `BAAI/bge-small-en-v1.5` embeddings, which run locally, with keyword matching.
- **Generation** uses `openai/gpt-oss-120b` on Groq, which sees only the question and the retrieved chunks.
- **Checking** is done in code: length, figures, names, conditions and advisory wording. A draft that fails is retried once, then replaced by a fixed sentence.

The reasoning behind each choice is in [docs/architecture.md](docs/architecture.md).

## Update the data

```bash
python -m src.ingestion.build                # fetch the pages and rebuild the index
python -m src.ingestion.build --skip-fetch   # rebuild from pages fetched earlier
```

The live index is replaced only if every page passes validation.

A GitHub Actions workflow, [refresh-data.yml](.github/workflows/refresh-data.yml), is scheduled to do this daily at 10:30 AM India time. It commits the result to `main` if the tests and retrieval check pass, so run `git pull` before you start work. You can also run it by hand from **Actions → Refresh data**. The app shows a notice when its data is more than 7 days old.

To see what is stored for a chunk:

```bash
python -m src.ingestion.show_embeddings --scheme hdfc-small-cap --topic exit_load
```

## Test

```bash
python -m pytest                          # unit tests
python -m tests.eval.run_retrieval dev    # retrieval quality on the real index
```

Neither uses your Groq limits.

## Project structure

```text
app.py              Streamlit page
config/             Scheme list, settings and links
data/               Processed facts, chunks and the search index
src/ingestion/      Fetch, parse, chunk, embed and build
src/query/          Personal data check, intent, scheme matching, retrieval, LLM and answer checks
src/pipeline.py     Connects the query steps; also the command-line tool
tests/              Unit tests, and the retrieval evaluation in tests/eval
docs/               Problem statement, architecture, edge cases, and evaluation and deployment plans
```

## Deploy

[render.yaml](render.yaml) sets the app up on Render, which asks for `GROQ_API_KEY` and `APP_PASSCODE` when the service is created. Follow [docs/deployment-plan.md](docs/deployment-plan.md).

## Known limitations

- **Secondary source.** Groww's figures may lag behind or differ from the fund house's own.
- **Depends on Groww's page layout.** If the layout changes, updates stop until the parser is fixed. The last good data stays in use.
- **Narrow coverage.** Regular plans, IDCW options and other funds are not covered.
- **Topics from the brief that are missing.** ELSS lock-in, statement downloads and capital gains reports are not in the source pages, so the assistant says so.
- **Latest figures only.** It has no past values.
- **One scheme per question, in English.**
- **Shared Groq limits.** The settings assume 100 requests a day across all visitors. Beyond that, replies work as they do without a key.
- **Questions go to a third party.** Those that need the LLM are sent to Groq after the personal data check, which relies on patterns and could miss something. Don't enter personal details.
- **Not fully evaluated.** Retrieval has been measured, but the planned end-to-end evaluation of LLM-written answers has not been run.
- **Terms not reviewed.** Groww's terms on reusing its data and Groq's data retention terms still need checking before wider use.

## Disclaimer

Facts-only. No investment advice. This project is not affiliated with Groww, HDFC Mutual Fund, AMFI or SEBI.
