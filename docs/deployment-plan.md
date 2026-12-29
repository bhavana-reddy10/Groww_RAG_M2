# Deployment Plan: Mutual Fund FAQ Assistant on Render

How to put the app from [implementation-plan.md](implementation-plan.md) online with [Render](https://render.com), and keep its data refreshed every day.

**Status (29 Dec 2026):** step 2 (code changes) is done and tested on Windows. Step 1 is next: the code is not on GitHub yet, and nothing is deployed.

## Summary

| Part | Where it runs |
|---|---|
| Streamlit app, with the search index and BGE model | One Render web service |
| Daily data refresh, 10:30 AM IST | GitHub Actions, as built in Phase 5 |
| Code and data | Private GitHub repository |
| LLM | Groq |

```mermaid
flowchart LR
    G[Groww pages] --> A[GitHub Actions<br/>10:30 AM IST]
    A -->|Commits data if<br/>all checks pass| R[(GitHub<br/>main branch)]
    D[Code changes] --> R
    R -->|Every push| B[Render build<br/>and index check]
    B -->|Passed| W[Live app]
    B -->|Failed| K[Previous version<br/>stays live]
    V[Visitor] --> W
    W --> Q[Groq]
```

## Decisions Needed

| Decision | Needed before | Default if unanswered |
|---|---|---|
| Render plan after the trial: Free ($0) or Starter ($7 a month) | Step 5 | Trial on Free, then move to Starter if people will use the app regularly |
| Who can open the app | Step 2 | Only people with a shared passcode |
| Groww's terms on reusing its data, and Groq's data retention terms | Sharing the link | Not reviewed, so share with testers only |

## Choosing a Plan

With PyTorch, the app was too big for Render's cheaper plans. It now runs the same BGE model with ONNX Runtime instead:

| Measure (on Windows, 29 Dec 2026) | Before, with PyTorch | Now, with ONNX Runtime |
|---|---|---|
| Memory after answering questions | About 570 MB (1 question, without the web server) | **About 276 MB** (20 questions, with the web server; 314 MB at its highest) |
| `dev` questions with all needed chunks in the top 3 | 165 of 165 | 165 of 165 |
| `holdout` questions with all needed chunks in the top 3 | 155 of 155 | 155 of 155 |

The two versions give almost identical vectors (similarity above 0.9999), so the current index and score threshold stay valid.

| Render plan | Memory | Price a month | With PyTorch | With ONNX Runtime |
|---|---|---|---|---|
| Free | 512 MB | $0 | Too small | Should fit |
| Starter (`0.5c-512mb`) | 512 MB | $7 | Too small | Should fit |
| Standard (`1c-2g`) | 2 GB | $25 | Fits | Not needed |

Prices and limits were checked on 29 Dec 2026. Memory on Render's Linux servers will differ, so step 4 measures it.

**Free or Starter:** a Free service sleeps after 15 minutes without visitors, takes about a minute to wake, and has only 0.1 CPU. That is acceptable for a trial. Starter does not sleep.

## Steps

### Step 1: Put the project on GitHub

1. Create an empty **private** repository, without a README.
2. Commit and push the project to `main`. Check that `.env` is not in the commit.
3. Run **Actions → Refresh data → Run workflow** once.

**Done when:** the run passes and commits new data. If Groww blocks GitHub's servers, use the fallback in the implementation plan (Windows Task Scheduler), and have it push the new data as well.

### Step 2: Prepare the code

| # | Task | Files |
|---|---|---|
| 1 | Replace PyTorch with ONNX Runtime. Keep the same model, query instruction and normalised vectors, and pin the model revision. | `src/ingestion/embed.py`, `src/ingestion/chunk.py`, `requirements.txt` |
| 2 | Update the tests, and remove the PyTorch package index from the refresh workflow | `tests/test_build.py`, `.github/workflows/refresh-data.yml` |
| 3 | Rebuild the index, then run `pytest` and both retrieval checks | `data/` |
| 4 | Add the passcode screen: read `APP_PASSCODE` from the environment, keep the disclaimer visible, and never log what is typed. Without the variable, the app opens as it does now, for local use. | `app.py`, `tests/test_app.py`, `.env.example` |
| 5 | Add the Render configuration | `render.yaml` |

`requirements.txt` pins `tokenizers` to 0.23.3. Do not move to 1.0 without changing `src/ingestion/embed.py`, because it removed functions used there.

The configuration is in [render.yaml](../render.yaml).

Why these settings:
- **Retrieval check in the build:** it downloads the model and stops the deployment if the index is damaged or retrieval gets worse. Render's health check cannot do this, because Streamlit reports healthy before the index is loaded.
- **`commit`, not `checksPass`:** the daily data commit is made with GitHub's built-in token, which starts no other workflow. Waiting for checks on it could block the deployment.
- **`PYTHON_VERSION`:** Render's default is a newer Python than the one tested.

**Done:** in a clean environment without PyTorch, all 535 tests and both retrieval checks pass. The passcode page was checked in Chrome at desktop and phone width.

### Step 3: Create the Render service

1. Sign in to Render with GitHub, and give it access to **this repository only**.
2. Choose **New → Blueprint** and select the repository. Render reads `render.yaml`.
3. Enter `GROQ_API_KEY` and `APP_PASSCODE` when asked. Use at least 12 random characters for the passcode, because wrong tries are not limited. If it is left empty, the app is open to everyone. Render asks only when the service is first created; change them later under **Environment**.
4. Start the deployment and follow the build log.

**Done when:** the service is live at its `onrender.com` address.

### Step 4: Test the live app

| Check | Pass |
|---|---|
| Passcode screen | Wrong passcode refused, right one accepted, disclaimer visible |
| The three example questions | Correct answer, source link and date |
| Advice, personal data and unknown-scheme questions | Same replies as on your computer |
| Page at desktop and phone width | Matches the local app, including fonts |
| Memory, after 20 questions in 3 browser tabs | Below 400 MB, leaving room to spare |
| First answer after a restart, and after sleeping | Record the time. On Free, decide whether it is acceptable. |
| Render logs | No question text, personal data or keys |
| Model files | Loaded from the build, not downloaded again at start |
| Without a working Groq key | Clear questions still get the fixed sentences |

The last check needs a temporary wrong key. Restore the real one afterwards.

Render's documentation does not confirm that model files saved during the build are kept. If they are not, the app downloads them when it starts, which is slower but works.

**Done when:** every check passes, or the difference is recorded and accepted.

### Step 5: Test the daily refresh and go live

1. Run the **Refresh data** workflow by hand. Confirm that its commit starts a Render deployment and the new date appears in the app.
2. If the commit does not start one, call Render's deploy hook at the end of the workflow, with its URL stored as a GitHub secret.
3. Practise a rollback, then turn automatic deployment back on (see below).
4. Choose Free or Starter, and update `plan` in `render.yaml`.
5. Complete Phase 6 of the implementation plan (evaluation and README) before sharing the link beyond testers.

**Done when:** three scheduled refreshes in a row reach the live app without help.

## Running It

| Situation | What to do |
|---|---|
| Daily refresh fails | GitHub notifies you. The app keeps the last good data and shows a notice once it is more than 7 days old. |
| Deployment fails | The previous version stays live. Read the build log, fix the cause and push. |
| A bad version is live | In Render, open **Deploys**, choose the last good one and select **Rollback**. This **turns off automatic deployment**, so daily data stops arriving until you turn it back on in Settings. |
| Groq key exposed | Create a new key at Groq, update it in Render, then delete the old one |
| Passcode shared too widely | Change `APP_PASSCODE` in Render |

**Limits to watch**

| Limit | Amount | What it means here |
|---|---|---|
| Render build time | 500 minutes a month | One build a day must average under about 16 minutes. When it runs out, new builds stop until the next month, and so do data updates. |
| Render Free hours | 750 a month | Enough for one service |
| Render bandwidth | 5 GB a month | Enough for a demo |
| Groq | 100 requests a day, 10 a minute | Shared by all visitors. After that, clear questions get fixed sentences and unclear ones a request to rephrase. |

Each daily deployment restarts the app, so anyone using it at that moment loses their conversation. Conversations are never saved, as designed.

## Risks

| Risk | Response |
|---|---|
| Memory is higher on Render than in the test | Step 4 measures it before launch. Move to Standard ($25) if it does not fit. |
| Free plan is too slow with 0.1 CPU | Move to Starter |
| Strangers use up the Groq limit | Passcode. Render's own IP restrictions need its Scale or Enterprise workspace plan. |
| Groww's or Groq's terms do not allow this use | Review both before sharing the link. Keep the repository private. |
| Model download fails during a build | The build fails and the previous version stays live. Deploy again later. |

## Launch Checklist

- [ ] Repository is private and contains no secrets
- [x] All tests and both retrieval checks pass without PyTorch
- [ ] Every check in step 4 passes
- [ ] A scheduled refresh has reached the live app
- [ ] Rollback practised, and automatic deployment back on
- [ ] Groww and Groq terms reviewed
- [ ] Phase 6 evaluation and README complete

## Sources

Render documentation, read on 29 Dec 2026: [plans](https://render.com/docs/compute-plans), [pricing](https://render.com/pricing), [free services](https://render.com/docs/free), [`render.yaml`](https://render.com/docs/blueprint-spec), [deployments](https://render.com/docs/deploys), [Python version](https://render.com/docs/python-version), [health checks](https://render.com/docs/health-checks), [rollbacks](https://render.com/docs/rollbacks), [IP restrictions](https://render.com/docs/inbound-ip-rules).
