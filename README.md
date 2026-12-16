# RTI-Helper — Civic Filing & Section 19(1) Appeal Workbench

![Tests Passing](https://img.shields.io/badge/Tests-26%2F26%20Passing-10B981)
![Eval Scenarios](https://img.shields.io/badge/Eval%20Harness-36%20Scenarios-2563EB)
![FastAPI + React](https://img.shields.io/badge/Stack-FastAPI%20%2B%20React%2018-009688?logo=fastapi&logoColor=white)
![Zero-Key Capable](https://img.shields.io/badge/Service%20Ladder-Zero--Key%20Ready-0E7C66)
![License: MIT](https://img.shields.io/badge/License-MIT-slate)

Privacy-first **Right to Information (RTI) Act, 2005** drafting, authority routing, statutory validation, deadline tracking, and **Section 19(1) First Appeal** workbench built with **React 18 (Vite)** and **FastAPI**.

Describe a civic or administrative problem in plain English, Hindi, or Tamil. **RTI-Helper** reframes grievances into record-seeking Section 2(f) queries, routes them to verified Central or State public authorities, audits the letter against a **12-rule statutory & single-subject validator**, exports **Word (`.docx`)**, **print-ready PDF**, and **RFC 5545 `.ics` deadline reminders**, and drafts **Section 19(1) First Appeals** when replies are delayed or improperly refused.

![RTI-Helper Civic Filing & Appeal Workbench](results/workbench_preview.png)

> [!NOTE]
> **Free-Tier API Keys & Forking:** When deployed on free-tier LLM keys (`GROQ_API_KEY`, `GROQ_API_KEY_BACKUP`, `GEMINI_API_KEY`, `GEMINI_API_KEY_BACKUP`), rate limits or cold starts may occur. **Fork [`23f3000375/RTI-Helper`](https://github.com/23f3000375/RTI-Helper)** and deploy with [`render.yaml`](render.yaml) using your own keys in `backend/.env` (or run in zero-key `LLM_PROVIDER=mock` mode).

## Architecture & Resilient Zero-Key Service Ladder

```mermaid
flowchart LR
    U["Browser (React 18 + Local PII Merge)"] -->|"PII Redacted"| A["1. Analyze Node"]
    A --> R["2. Hybrid Subword + BM25 Router"]
    R --> D["3. Code-Owned Sec 6(1) Draft + 12-Rule Validator"]
    D --> E["4. DOCX / PDF / .ics Deadlines"]
    E --> F["5. Outcome Classifier & Sec 19(1) First Appeal Drafter"]
    subgraph Ladder["Graceful Service Ladder (Never Errors)"]
      L0["L0: Reviewed Playbook (0 LLM Calls)"] --> L1["L1: SHA-256 TTL Cache"] --> L2["L2: Weighted Multi-Provider Pool"] --> L3["L3: Guided Keyless Mode"]
    end
    A -.-> Ladder
```

### Core Engineering Principles
- **Zero-Key Service Ladder**: Every provider API key can be removed and the entire 5-step flow (playbook matching, hybrid routing, 12-rule deterministic validation & auto-fix, `.docx` / PDF / `.ics`, and Section 19(1) First Appeal drafting) continues working at **sub-3 ms latency**.
- **Weighted Open-Model Provider Pool (`backend/app/llm.py`)**: Unified OpenAI-compatible adapter supporting **Groq, Cerebras, OpenRouter, Cloudflare Workers AI, Gemini, and local Ollama** with `quality` / `cheap` lanes, automatic `429`/`5xx` circuit-breaker cooldowns, JSON-repair retry, and an IST daily budget cap (`DAILY_LLM_CASES`).
- **Privacy by Design (`backend/app/redact.py`)**: Phone numbers, email addresses, PAN, and 12-digit Aadhaar-like identifiers are stripped via regex *before* any optional LLM call. Applicant name, postal address, and payment references stay in browser memory (`localStorage` opt-in) with **zero server database**.
- **Code-Owned Legal Scaffolding (`backend/app/nodes/draft.py` & `appeal.py`)**: Generative models never author statutory boilerplate, fees, or deadlines.

## What Was Upgraded in v1.0 (Merged from `feat/backend-prototype`)

All previously open P1/P2 roadmap items and KB verification blockers have been completed and verified:

1. **Verified Multi-State & Central Knowledge Base (`backend/app/kb/`)**:
   - **24 Verified Authorities** (`verified: true`) populated with official headquarters postal addresses, current legal entity names (including **TNPDCL**, formerly TANGEDCO, at `144 Anna Salai, Chennai 600002`), CPIO/FAA designations, and official portals (`rtionline.gov.in` & `rtionline.tn.gov.in`).
   - **Verified Multi-State Fee & Payment Rules (`states.json`)**: High-confidence verified rules for **Central Government**, **Tamil Nadu** (`Rule 3(a), TN RTI Fees Rules 2005` — `₹10` online at `rtionline.tn.gov.in` or Court-Fee Stamp / DD / Treasury Challan `DPC 0070-60-118-AA-0005`; explicit warning against Indian Postal Orders for TN state bodies), **Karnataka** (`rtionline.karnataka.gov.in`), **Maharashtra** (`rtionline.maharashtra.gov.in`), and **Delhi** (`rtionline.delhi.gov.in`).
   - **8 Reviewed Statutory Playbooks** (`reviewed: true`) with English, colloquial, Hindi, and Tamil triggers.
2. **P1 — Post-Filing Outcome Classifier & Section 19(1) First Appeal Drafter (`backend/app/nodes/appeal.py`, `POST /api/appeal`, Step 5 UI)**:
   - Classifies post-30-day outcomes into 5 statutory appellate grounds (**Section 7(2) Deemed Refusal + Section 7(6) Free Supply**, **Incomplete/Evasive Reply**, **Section 8(1) Exemption + Section 10 Severability**, **Unreasonable Copying/Search Fee**, and **Section 6(3) Failure to Transfer**) and generates a complete Section 19(1) First Appeal with `.docx` and PDF export.
3. **Hybrid Subword + Okapi BM25 Multilingual Retrieval (`backend/app/retrieval.py`)**:
   - Blends normalized Okapi BM25 with character 3/4-gram + word TF-IDF cosine similarity and colloquial synonym expansion, enabling accurate routing on zero-acronym citizen descriptions as well as **Hindi (Devanagari)** and **Tamil** queries.
4. **12-Rule Statutory, Section 8(1)(j) Privacy & Single-Subject Validator (`backend/app/nodes/validate.py`)**:
   - Enforces word limit, 3–7 question range, no `why`-questions, no Section 6(2) personal justification, statute citations, fee declaration, **Section 8(1)(j) third-party personal data exclusion** (with deterministic safe auto-redaction), neutral tone, and **single-subject / multi-department mixing detection**.

## Evaluation Harness & Measured Results (`eval/scenarios.jsonl`, `n = 36`)

Reproduce all metrics and regenerate charts offline (`$0` API spend) via `python eval/run_eval.py`:

![Authority Router & Validator Evaluation](results/router_and_validator_eval.png)

![Section 19(1) Outcome Classifier & Stage Latency](results/appeal_and_latency_eval.png)

| Evaluation Dimension (`n = 36` Scenarios) | Pre-Upgrade Baseline | Upgraded v1.0 | Notes |
| :--- | ---: | ---: | :--- |
| **Authority Router Top-1 (Overall)** | 63.9% | **100.0%** | Hybrid Subword TF-IDF + BM25 |
| **Authority Router Top-1 (Colloquial No-Acronym, `n = 14`)** | 85.7% | **100.0%** | Bridges `payslip` -> `EPFO`, `FASTag` -> `NHAI` |
| **Authority Router Top-1 (Hindi & Tamil, `n = 10`)** | 0.0% | **100.0%** | Unicode Devanagari & Tamil indexing |
| **12-Rule Validator Hard-Rule Pass Rate** | 77.8% (raw) | **100.0%** | Deterministic `fix_requests` auto-repair (0 LLM) |
| **Section 19(1) Outcome Classifier Accuracy** | — | **100.0%** | 5 statutory appellate grounds |
| **Zero-Key Pipeline Latency (`p50` / `p95`)** | — | **< 1.0 ms / < 3.2 ms** | Analyze + Route + Validate + Appeal |

## Repository Structure

```text
RTI-Helper/
├── backend/
│   ├── app/
│   │   ├── kb/                         # Verified authorities.json, states.json, playbooks.json, rti_act.json
│   │   ├── nodes/                      # analyze.py, route.py, draft.py, validate.py, appeal.py
│   │   ├── deadlines.py                # Sec 7(1) / 5(2) / 19(1) deadline math & RFC 5545 .ics builder
│   │   ├── export.py                   # python-docx formatted letter & appeal exporter
│   │   ├── llm.py                      # Multi-provider failover pool (Groq/Cerebras/OpenRouter/Gemini/Ollama)
│   │   ├── main.py                     # FastAPI endpoints + rate limiting + CORS
│   │   ├── orchestrator.py             # Playbook -> TTL Cache -> LLM Pool -> Guided service ladder
│   │   ├── redact.py                   # Regex PII scrubber (phone, email, PAN, 12-digit ID)
│   │   └── retrieval.py                # Hybrid Subword TF-IDF + Okapi BM25 multilingual router
│   ├── tests/                          # 26 automated tests (test_core, test_api, test_route_pool, test_upgrades)
│   ├── Dockerfile                      # Backend-scoped container image
│   └── requirements.txt
├── frontend/
│   ├── src/                            # React 18 5-step workbench (App.jsx, api.js, styles.css)
│   ├── vercel.json                     # Vercel SPA deployment configuration
│   └── vite.config.js                  # Local /api dev proxy to :8000
├── eval/
│   ├── run_eval.py                     # 36-scenario benchmark runner & matplotlib proof plotter
│   └── scenarios.jsonl                 # Frozen English, colloquial, Hindi & Tamil evaluation suite
├── results/
│   ├── workbench_preview.png           # Rendered 5-step React civic workbench preview
│   ├── router_and_validator_eval.png   # Router & 12-rule validator ablation chart
│   ├── appeal_and_latency_eval.png     # First Appeal classifier & latency chart
│   └── eval_summary.json               # Machine-readable benchmark results
└── Dockerfile                          # Root-level Dockerfile (port 7860, Hugging Face Spaces ready)
```

## Quick Start (Local Development)

```bash
# 1. Start the FastAPI backend (works with zero API keys; optional keys go in backend/.env)
cd backend
python -m venv .venv
# Linux / macOS: source .venv/bin/activate
# Windows PowerShell: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000

# Run all 26 automated unit & integration tests (zero network needed)
pytest -v

# 2. Start the React frontend (separate terminal)
cd frontend
npm install
npm run dev                     # Opens http://localhost:5173 (proxies /api -> :8000)

# 3. Reproduce the 36-scenario evaluation harness & regenerate charts
python eval/run_eval.py
```

## Free-Tier Deployment Guide

1. **Backend (Hugging Face Docker Space or Render Free Web Service)**:
   - Point directly to the repository root `Dockerfile` (exposes port `7860` for Hugging Face Spaces) or `backend/Dockerfile` on Render.
   - Add optional provider keys (`GROQ_API_KEY`, `GROQ_MODEL_QUALITY`, etc.) as environment secrets and set `CORS_ORIGINS` to your Vercel frontend URL.
   - Free hosts sleep when idle; the React frontend automatically polls `/api/status` and displays a graceful wake-up notice.
2. **Frontend (Vercel Hobby — Free)**:
   - Import the repo in Vercel with **Root Directory** set to `frontend`.
   - Set environment variable `VITE_API_BASE` to your deployed backend URL (never put LLM API keys in frontend variables).

## Disclaimer

RTI-Helper is an open-source civic drafting and educational tool, not legal advice and not affiliated with any government authority. Verify portal listings and state-specific rules on official portals (`rtionline.gov.in`, `rtionline.tn.gov.in`, etc.) before filing.

## License

Released under the [MIT License](LICENSE).
