# Implementation Plan: Mutual Fund FAQ Assistant (Facts-Only)

Based on [architecture.md](architecture.md) (cited below as "Arch") and [problemStatement.md](problemStatement.md).

## Phase Overview

| Phase | Goal | Depends on | Result |
|---|---|---|---|
| 0 | Project setup | – | Installable project with config and tests running |
| 1 | Ingestion | 0 | Searchable index built from 5 Groww pages |
| 2 | Query safety and retrieval | 1 | Correct chunks, refusal or clarification for any query; no LLM answers yet |
| 3 | Answer generation | 2, Groq API key | Complete, validated responses from the command line |
| 4 | User interface | 3 | Working Streamlit app that follows the Stitch design |
| 5 | Daily data refresh | 4, GitHub repository | Data updated from Groww every day by GitHub Actions |
| 6 | Evaluation and handover | 5 | Measured results and README |

Finish each phase's exit criteria before starting the next.

```mermaid
flowchart LR
    P0[Phase 0<br/>Setup] --> P1[Phase 1<br/>Ingestion]
    P1 --> P2[Phase 2<br/>Safety and retrieval]
    P2 --> P3[Phase 3<br/>Answer generation]
    P3 --> P4[Phase 4<br/>User interface]
    P4 --> P5[Phase 5<br/>Daily refresh]
    P5 --> P6[Phase 6<br/>Evaluation]
    D2{{Factsheet link}} -.-> P2
    D3{{Groq API key}} -.-> P3
    D5{{GitHub repository}} -.-> P5
    D4{{Extra sources<br/>for known gaps}} -.-> P6
```

Hexagons are decisions or inputs from the project owner.

## Decisions Needed

| Decision | Needed before | Default if unanswered |
|---|---|---|
| Groww accepted as an exception to "official sources only" | Phase 1 | **Decided (28 Dec 2026):** yes, and disclosed in the README |
| Schemes to cover | Phase 1 | **Decided:** the five HDFC schemes |
| HDFC factsheet link, checked in a browser | Phase 2, task 3 | **Done:** marked as verified on 27 Dec 2026 |
| LLM provider | Phase 3 | **Decided (28 Dec 2026):** Groq, `openai/gpt-oss-120b`. An API key is needed for Phase 3, task 2. |
| GitHub repository, and whether it is public or private | Phase 5 | Private, because the terms on reusing Groww's data have not been reviewed |
| Where the app runs | Phase 5, task 5 | On your own computer, using `git pull` to get new data |
| Add sources for ELSS lock-in and statement downloads | Phase 6 | Not added; the assistant says it lacks this information |

---

## Phase 0: Project Setup

| # | Task | Output |
|---|---|---|
| 1 | Create the folder structure from Arch §8 | `src/`, `config/`, `data/`, `tests/` |
| 2 | Create a Python 3.12 virtual environment and pinned dependencies | `requirements.txt` |
| 3 | Add settings: model name, top-k, score threshold, keyword boost, request delay, staleness limit | `config/settings.yaml` and its loader |
| 4 | Add `.env.example` and a `.gitignore` covering `.env`, the virtual environment and caches | Both files |
| 5 | Set up `pytest` with a test that loads the settings | `tests/test_config.py` |

The Groq package is added in Phase 3.

**Exit criteria**
- [x] Dependencies install in a clean environment
- [x] `pytest` passes

---

## Phase 1: Ingestion

Three stages: collect and parse (tasks 1–4), chunk (5–6), then embed and index (7–8). Review the files in `data/` after each stage.

```mermaid
flowchart TB
    subgraph A["Collect and parse"]
        T1[1. Source list] --> T2[2. Fetcher] --> T3[3. Raw storage] --> T4[4. Parser and validator]
    end
    T4 --> R1{Records match<br/>live pages?}
    R1 -->|No| T4
    R1 -->|Yes| T5
    subgraph B["Chunk"]
        T5[5. Chunker] --> T6[6. Store and review]
    end
    T6 --> R2{Chunks correct?}
    R2 -->|No| T5
    R2 -->|Yes| T7
    subgraph C["Embed and index"]
        T7[7. BGE embeddings] --> T8[8. Index and build command]
    end
```

### Tasks 1–4: Collect and parse

**Task 1: Source list** → `config/sources.yaml`
- Add the five HDFC schemes with ID, AMC, scheme name, URL and aliases.
- Use the scheme name shown on the page. The build stops if they differ.
- Reject duplicate IDs and any URL outside `https://groww.in/mutual-funds/`.

**Task 2: Fetcher** → `src/ingestion/fetch.py`
- Fetch pages one at a time with a delay, timeout and limited retries.
- Use only the listed page URLs. Never call Groww's `/v1/api/*`, which `robots.txt` disallows.
- Use a generic User-Agent with no personal details.

**Task 3: Raw storage** → `data/raw/`
- Save each page's HTML plus a metadata file with URL, fetch time, status and SHA-256 hash.
- Allow later steps to run from saved files without refetching.

**Task 4: Parser and validator** → `src/ingestion/parse.py`, `validate.py`, `data/processed/*.json`
- Read the `__NEXT_DATA__` JSON and copy only the fields allowed in Arch §4.3.
- Take risk from `return_stats[0].risk`, **not** `nfo_risk`.
- Take managers from `fund_manager_details`, **not** `fund_manager`.
- Check that risk matches the level displayed on the page.
- Keep `Nil` exit load distinct from missing, and store an empty lock-in as "not stated".
- Exclude returns, ratings, rankings, peer comparisons and contact details.
- Stop with a clear error if a required field is missing.

**Checkpoint:** compare every processed record with its live page before chunking.

### Tasks 5–6: Chunk

**What the processed data shows (5 HDFC records, 27 Dec 2026)**

| Finding | Effect on chunking |
|---|---|
| Records are short facts; the longest chunk is 95 tokens against a limit of 512 | No splitting by size and no overlap |
| Riskometer, stamp duty and NAV date are the same for all 5 schemes, as are the minimum SIP and lumpsum (₹100). Tax text is the same for the 4 equity funds. | Full scheme name in every chunk, and always filter by scheme |
| Lock-in is "not stated" for all 5 | No `lock_in` chunks |
| Exit load applies within 1 year for the equity funds, but within 15 days for the Silver ETF FoF | Keep the wording in full. Still handle `Nil`, in case a scheme drops its exit load. |
| HDFC Silver ETF FoF has a different category, benchmark type, exit load period and tax rule | Take these from the record, never from a shared equity template |
| Launch date is not shown on the pages, and is 1 Jan 2013 for 3 schemes (probably the start of their Direct plans) | Leave it out until confirmed with the AMCs |

**Task 5: Chunker** → `src/ingestion/chunk.py`

Create one chunk per scheme per topic, from processed JSON only. Each chunk is the full scheme name, a label with common search terms, then the facts as short sentences.

| Topic | Label | Facts (processed fields) |
|---|---|---|
| `costs` | expense ratio (TER, annual fee) and stamp duty | `expense_ratio_pct`, `stamp_duty` |
| `exit_load` | exit load (fee for redeeming or withdrawing early) | `exit_load` |
| `investment_limits` | minimum investment (SIP and lumpsum) | `min_sip_inr`, `min_lumpsum_inr` |
| `risk_benchmark` | riskometer (risk level) and benchmark index | `riskometer`, `benchmark` |
| `nav_size` | NAV (price per unit) and fund size (AUM) | `nav_inr`, `nav_date`, `fund_size_inr_crore` |
| `tax` | capital gains tax on redemption (STCG and LTCG) | `tax` |
| `fund_profile` | fund profile | `category`, `sub_category`, `amc`, `isin`, `objective`, `fund_managers` |
| `lock_in` | lock-in period | `lock_in`, only when stated |

Example:

```text
HDFC Small Cap Fund Direct Growth: exit load (fee for redeeming or withdrawing early). Exit load of 1% if redeemed within 1 year.
```

Formatting rules:
- Copy exit load, tax, stamp duty and objective word for word, even where the source wording is awkward.
- Show the expense ratio to two decimals (`1.0` → 1.00%), as the page does.
- Show NAV as stored, with at least two decimals (`63.0` → ₹63.00, `155.076` → ₹155.076). Always include its date.
- Use Indian digit grouping (₹1,09,847.79 crore) and dates such as 24 Dec 2026.
- Skip a topic with no data. Never write "None", "null" or "not stated".

Expect **35 chunks** (5 schemes × 7 topics).

**Why this design:** drafts were tested with BGE small on 51 question phrasings per scheme, filtered by scheme. This was done on the earlier list of 10 schemes, which included these five, and has not been repeated on the HDFC schemes alone. The labels were written after seeing misses on the first 27 phrasings; the other 24 were new.

| Design | Right topic in top 3, first 27 phrasings | New 24 phrasings |
|---|---|---|
| 70 chunks, plain labels | 254 of 270 (94%) | 223 of 240 (93%) |
| **70 chunks, labels with search terms (chosen)** | **269 of 270 (99.6%)** | **236 of 240 (98%)** |
| 80 chunks, fund managers separate, plain labels | 254 of 270 (94%) | Not tested |

**Task 6: Store and review chunks** → `data/chunks/chunks.jsonl`
- Save chunk ID (`scheme_id:topic`), scheme ID, topic, text, source URL and fetch date.
- Stop, and keep the previous file, if a chunk:
  - exceeds 512 tokens, counted with the BGE tokenizer
  - does not start with its scheme name
  - contains an empty value
  - has a duplicate ID
- Print chunks per scheme and topic. Report any total other than 35, but don't fail, because lock-in data may appear later.
- Read through all chunks for wrong values, awkward text or excluded content.

**Carry forward to Phase 2:** the score threshold cannot detect missing topics. In the test, unrelated questions scored about 0.45, but questions about launch date, lock-in, statements, holdings and portfolio turnover scored 0.74–0.84, the same range as answerable ones. Handle these as known gaps (Phase 2, task 4), with `NOT_FOUND` in Phase 3 as the backstop.

### Tasks 7–8: Embed and index

**Task 7: Embeddings** → `src/ingestion/embed.py`
- Use `BAAI/bge-small-en-v1.5` (384 dimensions) and normalise the vectors.
- Add the BGE query instruction to queries only, not chunks.
- Read the model name from settings so BGE large can be tested later.

**Task 8: Index and one-command build** → `src/ingestion/build.py`, `src/vector_store.py`, `data/index/`
- Save vectors, metadata and a manifest (model, dimensions, build time, source hashes).
- Build in a temporary folder and replace the live index only if every check passes.
- Provide `python -m src.ingestion.build`, with an option to skip fetching.

**Tests:** parser against a saved page; missing field; `Nil` exit load; risk mismatch; chunk count and token limit; chunk formatting rules; conditional exit loads kept in full; no launch date or empty values in chunks; failed build leaves the old index intact.

**Exit criteria**
- [x] 5 validated records match their live pages (checked by script on 27 Dec 2026; ISIN and launch date are not displayed on the pages, so they could not be checked)
- [x] 35 reviewed chunks, or any difference explained
- [x] One command builds the index
- [x] A few sample searches, filtered by scheme, return the right topic (28 Dec 2026, after the cut to five schemes: 75 of 75 ranked first, using simple phrasings)

---

## Phase 2: Query Safety and Retrieval

Build the checks to run in this order:

```mermaid
flowchart TB
    Q[Question] --> P{PII found?}
    P -->|Yes| X1[PII notice]
    P -->|No| G{Known gap?}
    G -->|Yes| X2[Not in my sources]
    G -->|No| I{Intent?}
    I -->|Advisory| X3[Refusal with AMFI or SEBI link]
    I -->|Out of scope| X4[What the assistant covers]
    I -->|Unclear| X5[Ask to rephrase]
    I -->|Factual or performance| S{One supported scheme?}
    S -->|No| X6[Ask which scheme, or say not covered]
    S -->|Yes, performance| X7[Factsheet link]
    S -->|Yes, factual| R[Search that scheme's chunks]
    R --> H{Best similarity<br/>at least 0.6?}
    H -->|No| X2
    H -->|Yes| B[Add 0.1 to topics<br/>named by keyword]
    B --> K[Top 3 chunks]
```

| # | Task | Output |
|---|---|---|
| 1 | **PII guard:** detect PAN, Aadhaar, account numbers, OTPs, emails and phone numbers before anything else runs. Allow normal amounts and ISINs. | `src/query/pii.py` |
| 2 | **Intent classifier (rules):** factual, advisory, performance, out of scope. Mixed factual and advisory queries count as advisory. | `src/query/intent.py` |
| 3 | **Templates and links:** refusal, performance, clarification, not found, PII. Store AMFI, SEBI and factsheet links with verified dates. | `src/responses.py`, `config/links.yaml` |
| 4 | **Known gaps:** answer statement, capital gains report and lock-in queries with "not in my sources". Run this before scheme matching so users aren't asked for a scheme needlessly. | `src/query/intent.py` |
| 5 | **Scheme resolver:** aliases and small typos; one, several, none or unsupported schemes. | `src/query/resolver.py` |
| 6 | **Retriever:** hybrid search within one scheme, returning the top 3 chunks or nothing. See the retrieval strategy below. | `src/query/retriever.py` |
| 7 | **Pipeline and command-line runner:** connect the steps and show chunks or template output. | `src/pipeline.py` |

**Status (28 Dec 2026):** all seven tasks are built and tested. Run `python -m src.pipeline` to try questions, and `python -m tests.eval.run_retrieval dev` (or `holdout`) to measure retrieval.

### Retrieval strategy (task 6)

Retrieval is hybrid: embedding similarity, plus a boost for topics the question names by keyword. It runs only after the question is classed as factual and matched to one scheme.

1. **Filter:** search only the resolved scheme's 7 chunks.
2. **Embed:** embed the question as asked, with the BGE query instruction, and score each chunk by cosine similarity.
3. **Threshold:** if the best similarity is below 0.6, return nothing and reply "not in my sources". This check comes before the boost, so a keyword cannot rescue an unrelated question.
4. **Boost:** add 0.1 to each chunk whose topic is named by a keyword, such as "penalty" for `exit_load`. The keywords are the `TOPICS` rules in `src/query/intent.py`.
5. **Rank:** return the top 3 by boosted score, each with its original similarity and whether a keyword matched.

| Choice | Reason |
|---|---|
| Always filter by scheme | The same topic in two schemes is almost identical (similarity 0.85–0.99), so an unfiltered search could return the wrong fund |
| Add keywords to embeddings | One scheme's chunks all repeat its name and score close together, so similarity alone sometimes ranks the wrong topic first |
| Boost of 0.1 | Boosts of 0.05 and 0.1 did equally well. At 0.1, a much closer chunk can still win if a keyword misleads. |
| Threshold of 0.6 | Real questions scored 0.75 or more, and unrelated ones up to 0.55 |
| Top 3 | Covers questions on two topics, such as expense ratio and exit load. A question on more than three topics cannot be fully answered. |

The threshold cannot detect missing facts, because questions about them score as high as answerable ones. Known gaps (task 4) and `NOT_FOUND` (Phase 3) handle those.

`top_k`, `score_threshold` and `keyword_boost` are set in `config/settings.yaml`. After changing them, the keywords, the chunks or the embedding model, rerun both evaluation sets. Tune on `dev` only. Try BGE large only if retrieval misses its 95% target after the misses and keyword rules have been reviewed (Phase 6, task 4).

### Retrieval results

Results on the real index. Each question was asked for all five schemes. Rules were tuned on `dev` only.

| Measure | dev | holdout |
|---|---|---|
| Retriever: all needed chunks in the top 3 | 165 of 165 | 155 of 155 |
| Retriever: needed chunks ranked first | 160 of 165 | 151 of 155 |
| Full pipeline: all needed chunks returned | 160 of 165 | 150 of 155 |
| Unanswerable questions given chunks | 0 of 25 | 0 of 20 |
| Chunks from the wrong scheme | 0 | 0 |

The pipeline misses are one phrasing in each set, stopped before retrieval: "Do I pay anything if I take my money out of…" gets a request to rephrase, and "What is … compared against?" gets the reply that schemes are not compared. Both are safe but unhelpful. LLM classification (Phase 3, task 4) should handle the first; the second needs a rule change. The questions were written alongside the retriever, so real users' wording may do worse.

### Notes and checks

**Notes**
- Advice is checked before known gaps, unlike the diagram, so "Which ELSS fund should I buy for the lock-in?" is refused.
- A question counts as factual only if every word in it is known and neutral. Otherwise the user is asked to rephrase, because no list of advisory phrases can be complete.
- `config/links.yaml` holds one factsheet link, for HDFC. A link without a `verified_on` date is never shown; the reply points to the fund house's website instead.
- Other fund houses are listed in `OTHER_AMCS` in the resolver. Without that, "Axis small cap" would suggest HDFC Small Cap.
- For performance queries, resolve the scheme first, so the reply can name it alongside the HDFC factsheet link. If no scheme is named, ask which one.
- "Capital gains report" (statement) and "capital gains tax" (tax topic) must be handled differently.
- Rules handle clear cases here. LLM classification of ambiguous queries is added in Phase 3; until then, ask the user to rephrase.
- Log only intent, scheme, topic, outcome and latency, never query text.

**Tests:** PII examples and look-alikes; advisory phrasings; ambiguous queries such as "HDFC expense ratio"; similar fund names; one retrieval query per scheme and topic.

**Exit criteria**
- [x] No PII test query reaches logging or embedding
- [x] All advisory test queries are refused, or asked to rephrase if no advisory rule recognises them
- [x] Retrieval never returns another scheme's chunk
- [x] Correct topic in the top 3 for at least 95% of test queries
- [ ] Every configured link opens in a browser

---

## Phase 3: Answer Generation

This phase turns the retrieved chunks into a checked response:

```mermaid
sequenceDiagram
    participant P as Pipeline
    participant G as Generator
    participant L as LLM
    participant V as Validator
    participant R as Responses

    P->>G: Question and top 3 chunks
    G->>L: Prompt with context only
    L-->>G: Draft
    G->>V: Validate draft
    opt First draft fails
        V-->>G: Reason for failure
        G->>L: Retry once
        L-->>G: Second draft
        G->>V: Validate again
    end
    alt Valid draft
        V->>R: Approved answer
    else Second failure or LLM unavailable
        G->>R: Use fixed sentence for the topic
    else NOT_FOUND
        G->>R: Use not-found template
    end
    R-->>P: Response with one link and footer
```

### LLM and rate limits

**Provider:** Groq. **Model:** `openai/gpt-oss-120b`.

| Limit | Value | What it means here |
|---|---|---|
| Requests per minute | 10 | At most 10 LLM calls a minute, across all users |
| Requests per day | 100 | 100 questions at one call each, or 33 if every question needs three |
| Tokens per minute | 8,000 | About 5 calls a minute at 1,500 tokens each, so this is reached before the 10 requests |
| Tokens per day | 200,000 | An average of 2,000 tokens per call if all 100 requests are used |

Groq applies these limits to the whole organisation, so the app, development and evaluation share them.

**Calls per question**

| Case | Calls |
|---|---|
| PII, advice, known gap, performance or scheme unclear, when caught by rules | 0 |
| Clear factual question | 1, or 2 with a retry |
| Ambiguous question | 1 to classify, plus 1 or 2 if it proves factual |

**Staying within the limits**
- Aim for at most 1,500 tokens per call, counting prompt and output. The top 3 chunks take only about 220 tokens (BGE count). Measure real usage and adjust.
- Use low reasoning effort, and leave the reasoning out of the response. This model reasons before it answers, so set the output cap high enough that answers are not cut off. Treat a cut-off or empty answer as a failed draft.
- Keep rules first, and call the LLM to classify only what they leave unclear.
- On a rate-limit error (HTTP 429), do not wait or retry. Use the fixed sentence, or ask the user to rephrase if classification was the call that failed. Turn off the Groq client's automatic retries, which would use up more requests.
- After a 429, skip LLM calls until the `retry-after` time has passed.
- Log token counts and rate-limit errors, never the question. Groq's response headers show requests left today and tokens left this minute, but not tokens left today, so add those up from the logs.

| # | Task | Output |
|---|---|---|
| 1 | Write fixed fallback sentences for each topic, built from processed fields | `src/responses.py` |
| 2 | Add the LLM interface and Groq client: temperature 0, timeout, output cap and the rate-limit handling above. Read `GROQ_API_KEY` from the environment, and the model name and limits from settings. | `src/query/llm.py`, `config/settings.yaml`, `requirements.txt`, `.env.example` |
| 3 | Write the generator prompt: context only, exact figures, 3 sentences maximum, `NOT_FOUND`, no links | `src/query/generator.py` |
| 4 | Add LLM classification for ambiguous intents, restricted to the fixed labels with Groq's strict JSON schema mode | `src/query/intent.py` |
| 5 | Validate length, numbers, scheme name, advisory wording and absence of links | `src/query/validator.py` |
| 6 | Retry once if validation fails, then use the fallback sentence. Go straight to the fallback on a rate limit, timeout or outage. | `src/pipeline.py` |
| 7 | Add exactly one source link and the "Last updated from sources" footer in code | `src/responses.py` |

**Status (28 Dec 2026):** all seven tasks are built and tested with a fake LLM. Run `python -m src.pipeline` to ask questions; add `--debug` to see the chunks, checks and token counts.

Checked with the real LLM on 28 Dec 2026, reviewing each answer against the stored data:

| Check | Result |
|---|---|
| Expense ratio, exit load, minimum SIP, and riskometer with benchmark, for all 5 schemes | 20 of 20 correct |
| Tokens per call | About 420–800 |
| Rate limit reached (10 a minute) | Correct fixed sentence, or a request to rephrase |

This was a small check while building, not the Phase 6 evaluation.

**Notes**
- The build saves a copy of the processed records in `data/index/records/`, so answers are always checked against the data the live index was built from. An index built before Phase 3 must be rebuilt with `python -m src.ingestion.build --skip-fetch`.
- The validator also checks that each figure belongs to the right fact, that exit load and tax rates keep their conditions, and that the riskometer level, benchmark and manager names match the record.
- The LLM often leaves out the scheme name, so code adds it instead of using a second call.
- Questions about more facts than were retrieved skip the LLM, which would wrongly say the rest are not in the sources. The user gets fixed sentences and is asked to request the others separately.
- Questions containing their own figures, such as "Can I start with 500 rupees?", often end in the fixed sentence, because answers may not repeat figures that are not in the sources.
- Known limit: a false claim with no figure, name or opinion word is not detected. Look for these in Phase 6.

**Fallback (Arch §5.6):** use a fixed sentence for the topic rather than the whole chunk. Chunks such as `fund_profile` or `tax` could exceed the three-sentence limit.

**Tests** (with a fake LLM, so they are repeatable): invented number; four sentences; decimals and "Rs." in sentence counting; wrong scheme; inserted link; advisory wording; timeout; rate limit (429) while classifying and while answering; no calls before `retry-after` passes; cut-off or empty answer; `NOT_FOUND`; prompt injection.

**Exit criteria**
- [x] Expense ratio, exit load, minimum SIP, risk and benchmark are answered correctly for all 5 schemes
- [x] Every response type has at most 3 sentences, exactly one link and the footer
- [x] With the LLM unavailable, clear factual queries still get a correct fallback answer
- [x] When a rate limit is hit, the user gets a fallback or a request to rephrase, with no error or long wait
- [x] Average tokens per call measured, and within 2,000 (28 Dec 2026: about 620)

---

## Phase 4: User Interface

Build the page in Streamlit, following the Stitch design in [src/stitch_mutual_fund_faq_assistant/](../src/stitch_mutual_fund_faq_assistant/stitch_mutual_fund_faq_assistant/).

| Design file | Use it for |
|---|---|
| [Design system](../src/stitch_mutual_fund_faq_assistant/stitch_mutual_fund_faq_assistant/mutual_fund_faq_assistant_design_system.md) | Colours, type, spacing, corners and wording |
| [Welcome screen](../src/stitch_mutual_fund_faq_assistant/stitch_mutual_fund_faq_assistant/welcome/screen.png) ([HTML](../src/stitch_mutual_fund_faq_assistant/stitch_mutual_fund_faq_assistant/welcome/code.html)) | Page before the first question |
| [Answer screen](../src/stitch_mutual_fund_faq_assistant/stitch_mutual_fund_faq_assistant/answer/screen.png) ([HTML](../src/stitch_mutual_fund_faq_assistant/stitch_mutual_fund_faq_assistant/answer/code.html)) | Page after a question |

The HTML is a visual reference, not code to ship: it loads Tailwind from a CDN and its answer is hard-coded. The `components/` files named in the design system were not supplied, so take component styles from the two HTML files.

### Layout

```text
┌──────────────────────────────────────────────────────────────┐
│ Mutual Fund FAQ Assistant  Facts-only. No investment advice. │  always visible
├───────────────┬──────────────────────────────────────────────┤
│ Schemes       │ Welcome: heading and 3 example cards         │
│ covered       │   or                                         │
│               │ Answer: "All examples", question bubble,     │
│ What you can  │ answer card with source link and date        │
│ ask about     ├──────────────────────────────────────────────┤
│               │ [ Question box                     ] [ Ask ] │  always visible
└───────────────┴──────────────────────────────────────────────┘
```

| Element | Design value |
|---|---|
| Sidebar and main column | 260px and at most 760px; the sidebar collapses on small screens |
| Page, sidebar and card backgrounds | `#F7FAF8`, `#F1F4F3`, `#FFFFFF` |
| Main and secondary text | `#181C1C`, `#3E4947` |
| Accent for buttons, links and focus outlines | `#0F766E` |
| Question bubble | `#E8F3F0`, aligned right |
| Borders and corners | 1px `#D3DDD9`; 12px corners, or 8px for the disclaimer and topic labels |
| Notices only | Amber: `#FEF3C7` background, `#78350F` text, `#F59E0B` border |
| Font | Inter: 16px body, 28px welcome heading, 14px source line and sidebar |

Light mode only. Do not use red or green for figures, or add charts, ratings, returns, fund comparisons, invest buttons or third-party logos.

### Tasks

| # | Task | Output |
|---|---|---|
| 1 | **Theme:** set the colours, corners and font in Streamlit's theme, and put what the theme cannot do in one stylesheet. Serve Inter from the project, so visitors' browsers don't contact Google Fonts. | `.streamlit/config.toml`, `static/`, `src/ui/styles.css` |
| 2 | **Page frame:** fixed header with the title and **"Facts-only. No investment advice."**, and a sidebar with the covered schemes, "Direct plan, Growth option only" and the topics. Read scheme names from `config/sources.yaml`. Topics are labels, not buttons. | `app.py` |
| 3 | **Welcome view:** heading "Get quick facts about HDFC mutual funds", the line "Every answer comes with its source and date.", and the three example questions from Arch §6 as clickable cards. | `app.py` |
| 4 | **Question box:** fixed at the bottom, with an "Ask" button and "Don't enter personal details such as PAN, Aadhaar or phone numbers." Reject empty or over-long questions with a clear message, without shortening them or calling the pipeline. | `app.py`, `max_question_chars` in `config/settings.yaml` and `src/config.py` |
| 5 | **Answer view:** question bubble, then a card with the answer, one source link and "Last updated from sources: 27 Dec 2026". "All examples" clears the conversation and returns to the welcome view. | `app.py` |
| 6 | **Loading:** load the pipeline once and share it. Show a loading state on first load and while answering, and process repeated clicks once. | `app.py` |
| 7 | **Notices and errors:** cover the states below that the design does not show. | `app.py` |
| 8 | **Tests:** use Streamlit's `AppTest` with a fake pipeline, then compare the page with both screenshots at desktop and phone widths. | `tests/test_app.py` |

**Status (29 Dec 2026):** all eight tasks are built and tested. Run `streamlit run app.py` to open the page. It was checked in Chrome at 1280px and 390px wide, and the three examples were answered correctly with the real LLM.

### States not in the design

| State | Display |
|---|---|
| Refusal, clarification, performance or not found | The same white card, link and date as an answer. No warning colour, as these are normal replies. |
| Personal data found | The notice in a card. Replace the question bubble with "Question removed", and do not keep the question in the session. |
| Several questions in one session | Add each question and answer below the last, using the same bubble and card |
| Data older than `staleness_limit_days` | Amber notice above the conversation, with the true date |
| Index missing or unusable | Amber notice that the assistant is unavailable, with the question box disabled. Log the technical detail. |
| Unexpected error | Short message asking the user to try again, with no technical detail |

**Notes**
- Link to the full `source_url` of each response. The mock-up links to the Groww home page, which does not support the answer. Show only the site name as the label, such as "Source: groww.in".
- Show questions and answers as plain text, escaping any HTML or Markdown in them.
- Keep the conversation in Streamlit's session state only. The shared pipeline must not hold any user's questions.
- Streamlit's own markup can change between versions. Give containers keys and style those, keep the pinned Streamlit version, and check the page again after an upgrade.
- If a detail cannot be matched without fragile CSS, prefer the standard Streamlit component. The disclaimer, wording, source link and date are not optional.

- The app loads a rebuilt index by itself, at the next question or page load (Phase 5, task 5).
- Streamlit accepts connections from the local network by default. Add `--server.address localhost` to keep the page, and the Groq quota behind it, to one computer.

**Tests:** each example; each state above; empty and over-long questions; HTML in a question; personal data absent from the page and session; separate sessions.

**Exit criteria**
- [x] Welcome and answer views match the design at desktop width, and work at phone width
- [x] All three examples work when clicked
- [x] The disclaimer stays visible before and after answers, including in a long conversation
- [x] Every reply shows one working source link and its date
- [x] Refusals, clarifications, notices and errors display clearly
- [x] All controls work by keyboard, with a visible focus outline
- [x] Nothing is saved after the browser session ends

---

## Phase 5: Daily Data Refresh

A scheduled GitHub Actions workflow fetches the five Groww pages every day, runs the whole ingestion build, and commits the new index. The build command from Phase 1 already does the work; this phase runs it on a schedule, checks the result and gets it to the app.

```mermaid
flowchart TB
    C[Daily schedule<br/>or manual run] --> B["Build: fetch, parse, validate,<br/>chunk, embed, index"]
    B --> OK{Build passed?}
    OK -->|No| F[Run fails, GitHub notifies<br/>Last good data stays]
    OK -->|Yes| T{Tests and retrieval<br/>check passed?}
    T -->|No| F
    T -->|Yes| G[Commit data to<br/>the default branch]
    G --> A[App gets the commit<br/>and loads the new index]
```

| # | Task | Output |
|---|---|---|
| 1 | **Repository:** create the repository and check that `.env` is not committed. Ignore `data/raw/` (about 2.4 MB of HTML per run), but commit `data/processed/`, `data/chunks/` and `data/index/`. Use LF line endings, so Windows and Linux builds don't show false changes. | GitHub repository, `.gitignore`, `.gitattributes` |
| 2 | **Workflow:** run daily at 10:30 AM IST, with a manual "Run workflow" button. Use Python 3.12, and cache packages and the BGE model. Then run `python -m src.ingestion.build`. | `.github/workflows/refresh-data.yml` |
| 3 | **Checks before publishing:** run `pytest` and the `dev` retrieval check on the new index. `run_retrieval` always exits with 0 today, so make it fail below the 95% target, on any wrong-scheme chunk, or if an unanswerable question is given chunks. | `tests/eval/run_retrieval.py` |
| 4 | **Publish:** commit the three data folders only if every step passed. List changed facts, such as expense ratio, exit load, riskometer and benchmark, in the run summary, so unusual changes can be reviewed. | Workflow, `src/ingestion/changes.py` |
| 5 | **Load new data in the app:** the app loads the index once, so new data does not appear until a restart. Reload the shared pipeline when any index file changes, keeping the current one if the new index cannot be loaded. | `app.py`, `tests/test_app.py` |
| 6 | **Trial:** start one run by hand, then let the schedule run for three days. | Successful runs in the Actions tab |

**Status (29 Dec 2026):** tasks 1–5 are built and tested on Windows, except that the GitHub repository still has to be created and the code pushed. The workflow's commands were rehearsed in a separate clone with a live fetch: all checks passed and only the data files were committed. A forced failure committed nothing. Task 6 has not started, so nothing has run on GitHub yet.

**Schedule and settings**

| Setting | Value | Reason |
|---|---|---|
| Schedule | `cron: "30 10 * * *"` with `timezone: "Asia/Kolkata"` | 10:30 AM IST, chosen by the project owner. GitHub can start scheduled runs late, or drop them, when it is busy. |
| Days | Every day, including weekends | NAV doesn't change on non-business days, but other facts can, and the "last updated" date stays current |
| Permissions | `contents: write` only | Enough to commit the data |
| Concurrency | One run at a time | Two runs cannot commit over each other. `build.lock` only works within one machine. |
| Time limit | 30 minutes | Stops a stuck run |
| Secrets | None | Ingestion and its checks do not use Groq, so the refresh uses none of the daily request limit |

**Notes**
- Commit after every successful run, even if no fact changed, because the fetch date shown to users has changed.
- If one page fails, nothing is published for any scheme. The app keeps the last good data with its true date, and shows the stale-data notice once that data is more than 7 days old (`staleness_limit_days`).
- **Main risk:** Groww may block requests from GitHub's servers, although they work from your computer. The first manual run tests this. If it is blocked, don't try to get around the block. Run the same build daily with Windows Task Scheduler instead.
- The commit updates GitHub, not the running app. An app on your own computer needs `git pull`; a hosted app must be set to redeploy or pull when the branch changes.
- GitHub's built-in token does not start other workflows when it pushes. If deployment later uses a workflow, start it explicitly.
- Scheduled workflows run only from the default branch. In a public repository, GitHub turns them off after 60 days without activity.
- `data/raw/` on your computer will be older than the committed index. Do a full build there, because `--skip-fetch` would bring back old data.

**Tests:** changed-facts summary, with and without changes; retrieval check fails below its target; app loads a new index without a restart; app keeps working if the new index is damaged.

**Exit criteria**
- [ ] A manual run fetches all 5 pages from GitHub and commits a new index
- [ ] The schedule runs on three days in a row without help
- [ ] A forced failure commits nothing and sends a notification
- [x] The app shows the new "Last updated from sources" date without a restart, once it has the new commit
- [ ] No secrets or raw HTML in the repository

---

## Phase 6: Evaluation and Handover

| # | Task | Output |
|---|---|---|
| 1 | Build a question set with expected results: factual, advisory, performance, ambiguous, out of scope, PII and known gaps | `tests/eval/questions.jsonl` |
| 2 | Write a runner that reports the measures below | `tests/eval/run_eval.py` |
| 3 | Tune the threshold, rules and prompt. Keep some questions aside for the final check. | Updated settings |
| 4 | Compare BGE large only if retrieval misses its target | Recorded comparison |
| 5 | Write the README: setup, AMC and schemes, architecture, limitations, disclaimer | `README.md` |
| 6 | Follow the README in a clean environment | Confirmed setup |

**Fitting the evaluation into Groq's limits:** [eval.md](eval.md) asks for three runs with the real LLM. At 100 requests a day, one day covers three runs of about 30 questions at one call each, with little left for retries. The runner should therefore:
- pace itself to stay under 10 requests and 8,000 tokens a minute
- save progress, so a run can resume the next day
- report answers that used the fallback because of a rate limit separately, and rerun them, so they don't count as LLM results

Use the fake LLM for all other testing.

**Targets (Arch §12)**

| Measure | Target |
|---|---|
| Parsed fields match live pages | 100% |
| Correct scheme and topic in the top 3 | ≥ 95% |
| Factually correct answers | ≥ 95%, with no wrong-scheme answers |
| Format rules followed | 100% |
| Advisory queries refused | 100% of test set |
| Factual queries wrongly refused | ≤ 5% |
| PII queries blocked | 100% of test set |

Expected answers must come from the same fetched data, because figures such as NAV and expense ratio change. Pause the daily refresh, or don't pull new data, during an evaluation run.

**Exit criteria**
- [ ] All targets met, or misses documented as limitations
- [ ] README discloses the Groww source exception and coverage gaps
- [ ] Setup works from the README alone

---

## Main Risks

| Risk | Response |
|---|---|
| Groww changes its page structure | Validation stops the build and the previous index stays live |
| Groww blocks GitHub's servers, or the daily refresh fails | The last good data stays, with its true date and a notice after 7 days. Run the build from your own computer if blocked. |
| Groww data is outdated or wrong | Show the source and date; spot-check against AMC sites |
| Groww's terms restrict this use | Review them before sharing the project beyond a demo |
| Answer given for the wrong fund | Scheme filter, plus the scheme check on responses |
| Advice slips through | Rules, classifier, response check and evaluation set |
| Groq limits are reached (100 requests a day) | Rules first, low token use, and fixed sentences as fallback. Suits a demo; wider use needs higher limits. |
| Questions are sent to Groq, a third party | PII guard runs first; check Groq's data retention terms before sharing the app |

## Requirement Traceability

| Requirement | Phase and task |
|---|---|
| Scheme facts | 1.4–1.8, 2.6, 3.3 |
| ELSS lock-in and statement downloads | 2.4 (gap response unless sources are added) |
| Three sentences, one link, footer | 3.5–3.7 |
| Polite refusals with educational link | 2.2, 2.3 |
| Performance queries link to factsheet | 2.3 |
| No personal data | 2.1 |
| Minimal UI with disclaimer | 4.1–4.5 |
| "Last updated" date kept current | 5.2–5.5 |
| README | 6.5 |
