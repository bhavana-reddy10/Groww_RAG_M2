# Problem Statement: Mutual Fund FAQ Assistant (Facts-Only Q&A)

> Source: [problemStatement.txt](problemStatement.txt). Sections 1–10 restate the brief. Section 11 lists conflicts and gaps in the brief, and any decisions made on them.

## 1. Overview

Build a facts-only FAQ assistant for mutual fund schemes, using Groww as the reference product context. The assistant answers objective, verifiable questions by retrieving information exclusively from official public sources, such as AMC (Asset Management Company) websites, AMFI and SEBI.

It must strictly avoid investment advice, opinions and recommendations. Every response must include a single, clear source link and meet the constraints on clarity, accuracy and compliance below.

**Guiding principle:** accuracy over intelligence.

## 2. Objective

Design and implement a lightweight Retrieval-Augmented Generation (RAG) assistant that:

- Answers factual queries about mutual fund schemes
- Uses a curated corpus of official documents
- Provides concise, source-backed responses

## 3. Target Users

- Retail investors comparing mutual fund schemes
- Customer support and content teams handling repetitive mutual fund queries

## 4. Corpus

The brief asks for one AMC to be selected, and supplies these Groww scheme pages as the data source. All five are HDFC schemes, so the selected AMC is **HDFC**.

| # | Scheme (Direct Growth) | URL |
|---|---|---|
| 1 | HDFC Mid Cap Fund | https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth |
| 2 | HDFC Small Cap Fund | https://groww.in/mutual-funds/hdfc-small-cap-fund-direct-growth |
| 3 | HDFC Large Cap Fund | https://groww.in/mutual-funds/hdfc-large-cap-fund-direct-growth |
| 4 | HDFC Silver ETF FoF | https://groww.in/mutual-funds/hdfc-silver-etf-fof-direct-growth |
| 5 | HDFC Multi Cap Fund | https://groww.in/mutual-funds/hdfc-multi-cap-fund-direct-growth |

AMC and scheme names are taken from the URLs, not checked against the live pages.

## 5. Functional Requirements

### 5.1 Factual answers

The assistant must answer facts-only queries, such as:

- Expense ratio of a scheme
- Exit load details
- Minimum SIP amount
- ELSS lock-in period
- Riskometer classification
- Benchmark index
- Process to download statements or capital gains reports

### 5.2 Response format

Every response must have:

- A maximum of **3 sentences**
- **Exactly one** citation link
- The footer: `Last updated from sources: <date>`

### 5.3 Refusal handling

The assistant must refuse non-factual or advisory queries, such as "Should I invest in this fund?" or "Which fund is better?"

Refusals should:

- Be polite and clearly worded
- Reinforce the facts-only limitation
- Provide a relevant educational link (e.g., an AMFI or SEBI resource)

### 5.4 User interface

A simple, minimal interface with:

- A welcome message
- Three example questions
- A visible disclaimer: **"Facts-only. No investment advice."**

## 6. Constraints

### 6.1 Data and sources

- Use only official public sources (AMC, AMFI, SEBI)
- Do not use third-party blogs or aggregator websites

### 6.2 Privacy and security

Do not collect, store or process:

- PAN or Aadhaar numbers
- Account numbers
- OTPs
- Email addresses or phone numbers

### 6.3 Content

- No investment advice or recommendations
- No performance comparisons or return calculations
- For performance-related queries, provide only a link to the official factsheet

### 6.4 Transparency

- Responses must be short, factual and verifiable
- Every answer must include a source link and last updated date

## 7. Expected Deliverables

- **README** covering:
  - Setup instructions
  - Selected AMC and schemes
  - Architecture overview (RAG approach)
  - Known limitations
- **Disclaimer snippet:** "Facts-only. No investment advice."

## 8. Success Criteria

- Accurate retrieval of factual mutual fund information
- Strict adherence to facts-only responses
- Consistent inclusion of valid source citations
- Proper refusal of advisory queries
- Clean, minimal and user-friendly interface

## 9. Out of Scope

Drawn from the constraints above:

- Investment advice, opinions, recommendations or speculative content
- Comparing fund performance or calculating returns
- Handling personal or account-specific data

## 10. Summary

The goal is a trustworthy, transparent and compliant mutual fund FAQ assistant. Users should receive only verified, source-backed financial information, without advisory bias or speculative content.

## 11. Open Questions

| # | Conflict or gap | Why it matters, or decision |
|---|---|---|
| 1 | The constraints allow only AMC, AMFI and SEBI sources and prohibit aggregators, but the listed corpus is only Groww pages. | **Decided (28 Dec 2026):** the listed Groww pages are accepted as a source, as an exception to section 6.1. |
| 2 | ELSS lock-in is a required query, but none of the listed schemes is identifiable as an ELSS fund. | The answer may not be in the corpus. |
| 3 | Performance queries must link to the official factsheet, but no factsheet URLs are supplied. | Links need to be sourced, even if factsheets are not ingested. |
| 4 | Statement and capital gains download steps are a required query, but only scheme pages are listed. | A help page may need to be added as a source. |
