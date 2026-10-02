# RTI-Helper 🇮🇳

> **Zero-cost, privacy-first Right to Information (RTI) assistant running fine-tuned retrieval and classification models entirely inside the browser.**

[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![CI](https://github.com/your-username/RTI-Helper/actions/workflows/ci.yml/badge.svg)](https://github.com/your-username/RTI-Helper/actions)
[![Demo](https://img.shields.io/badge/Live_Demo-Vercel%20%2F%20Pages-brightgreen)](https://your-username.github.io/RTI-Helper)

---

## 📌 Overview

The **Right to Information (RTI) Act, 2005** is a cornerstone of Indian civic accountability, yet citizen applications frequently fail due to preventable hurdles[cite: 1]:
* Submitting applications to the wrong public department or central authority[cite: 1].
* Asking for explanations, opinions, or reasons ("why") instead of officially recorded information.
* Inadvertently requesting third-party personal data covered under Section 8 exemptions.
* Missing the statutory 30-day response deadline or subsequent appeal schedules[cite: 1, 3].

**RTI-Helper** bridges this gap without costly API wrappers or privacy trade-offs[cite: 1]. Users describe their issue in plain language, and lightweight, fine-tuned, on-device models guide them through department routing, question risk analysis, statutory deadline tracking, and compliant document drafting[cite: 1, 2, 3].

---

## 🚀 Key Features

* **Authority Routing (Model A):** Ranks the top 3 central public authorities matching the user's grievance with confidence scores and contextual rationale[cite: 1, 3].
* **Question-Quality Tagger (Model B):** Analyzes individual questions for rejection risks (e.g., asking for reasons, vague scopes, hypothetical questions, or Section 8 personal data flags) and surfaces actionable rewrite guidance.
* **Deterministic Legal Rules Engine:** Deadlines, statutory fees, filing instructions, and appeal windows are computed via verified configuration files—never through hallucinating generative models.
* **Export Options:** Generates standardized Section 6(1) RTI applications (copyable text and PDF export), alongside `.ics` calendar events for statutory response windows and first-appeal deadlines.
* **100% Client-Side Privacy:** No user text, draft, or complaint ever leaves the browser. All inference runs locally via ONNX Runtime Web.

---

## 🧠 Machine Learning Architecture

```text
User Grievance & Draft Questions
               │
               ├──► [Model A: Authority Router] ────────► Top-3 Ranked Authorities
               │    (Fine-tuned Sentence Encoder via ONNX)
               │
               ├──► [Model B: Question-Quality Tagger] ──► Issue Flags & Rewrite Hints
               │    (Quantized Transformer Classifier)
               │
               └──► [Deterministic Rules Engine] ───────► Fees, .ics Calendar & PDF Draft
