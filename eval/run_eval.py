"""
P2 Spec Deliverable: Reproducible 36-scenario Evaluation Harness (`eval/scenarios.jsonl`).
Measures:
1. Authority Router Top-1 & Top-3 Accuracy: Legacy Lexical BM25 vs. Upgraded Hybrid Subword+BM25 Router
   across English, colloquial no-acronym paraphrases, and Hindi/Tamil citizen queries.
2. 12-Rule Statutory Validator Hard-Rule Pass Rate: Raw Uncleaned Questions vs. Deterministic Auto-Fix (`fix_requests`) vs. AI-Assisted Rewrite.
3. Post-Filing Section 19(1) Outcome Classifier Accuracy across 5 statutory appellate grounds.
4. End-to-End Service-Ladder Latency (p50 & p95 ms).
Generates:
- eval/scenarios.jsonl (36 frozen evaluation cases)
- results/eval_summary.json & results/eval_table.md
- results/router_and_validator_eval.png
- results/appeal_and_latency_eval.png
"""
from __future__ import annotations

import asyncio
import json
import statistics
import sys
import time
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import kb
from app.llm import MockProvider, Pool
from app.nodes.appeal import classify_outcome
from app.nodes.draft import build_letter
from app.nodes.validate import fix_requests, validate
from app.orchestrator import Orchestrator
from app.retrieval import rank_authorities, rank_authorities_bm25_only


SCENARIOS: list[dict] = [
    # --- 12 Standard English Scenarios ---
    {"id": "SC-01", "group": "english", "state": "tamil_nadu", "query": "Broken road full of potholes outside Anna Nagar 4th street for 8 months", "expected_authority": "tn-gcc", "raw_questions": ["Why has the corporation not repaired Anna Nagar 4th street?", "Provide complaint register entries for Anna Nagar 4th street since Jan 2026.", "Provide work order and sanctioned amount for repairs."], "appeal_note": "35 days passed and PIO has given no reply at all", "expected_outcome": "no_reply"},
    {"id": "SC-02", "group": "english", "state": "tamil_nadu", "query": "Metro water pipeline leaking sewage into drinking water line in Mylapore", "expected_authority": "tn-cmwssb", "raw_questions": ["Provide complaint log and action taken report for Mylapore water line since Feb 2026.", "Provide water quality test reports for this depot.", "Provide name and designation of Area Engineer responsible."], "appeal_note": "Reply skipped question 2 and gave a generic website link", "expected_outcome": "incomplete_or_evasive"},
    {"id": "SC-03", "group": "english", "state": "tamil_nadu", "query": "Frequent power cuts and pending domestic electricity meter transfer at Velachery", "expected_authority": "tn-electricity", "raw_questions": ["Provide file notings on my meter transfer application dated 10 Aug 2026.", "Provide prescribed timeline order for meter transfer.", "Provide transformer outage log for Velachery feeder since July 2026."], "appeal_note": "Rejected citing Section 8 confidential internal records", "expected_outcome": "section_8_rejection"},
    {"id": "SC-04", "group": "english", "state": "other", "query": "EPFO Form 19 provident fund withdrawal claim pending settlement for 60 days", "expected_authority": "central-epfo", "raw_questions": ["Why is my PF claim still pending?", "Provide file notings and action dates on PF claim ID since Oct 2026.", "Provide name and designation of dealing officer."], "appeal_note": "40 days passed with no response from CPIO", "expected_outcome": "no_reply"},
    {"id": "SC-05", "group": "english", "state": "other", "query": "Income tax ITR refund for AY 2026-27 not credited despite e-verification", "expected_authority": "central-income-tax", "raw_questions": ["Provide CPC processing log and file notings for ITR ack number.", "Provide recorded reason on file for holding refund.", "Provide circular fixing refund timeline."], "appeal_note": "PIO asked excessive search fee of thousands of rupees after 32 days", "expected_outcome": "unreasonable_fee"},
    {"id": "SC-06", "group": "english", "state": "other", "query": "Passport reissue stuck in police verification at Chennai RPO for 6 weeks", "expected_authority": "central-passport", "raw_questions": ["Provide date police verification report was received on file ARN.", "Provide certified copy of file notings on my passport application.", "Provide home address of the police constable who visited."], "appeal_note": "Denied citing Section 8(1) third party exemption without severability", "expected_outcome": "section_8_rejection"},
    {"id": "SC-07", "group": "english", "state": "other", "query": "IRCTC waitlisted train ticket cancelled automatically but refund missing", "expected_authority": "central-railways", "raw_questions": ["Provide refund settlement log for PNR transaction dated 12 Sep 2026.", "Provide railway circular on auto-cancelled waitlist refund SLA.", "Provide officer designation handling failed IRCTC settlements."], "appeal_note": "Returned saying not our department instead of transferring under Section 6(3)", "expected_outcome": "wrongful_transfer_refusal"},
    {"id": "SC-08", "group": "english", "state": "other", "query": "Class 12 CBSE board exam evaluated answer sheet certified copy delay", "expected_authority": "central-cbse", "raw_questions": ["Provide dispatch status and tracking record for answer book application.", "Provide CBSE circular on supplying evaluated answer scripts.", "Provide designation of Regional Officer responsible."], "appeal_note": "No response received even after 34 days", "expected_outcome": "no_reply"},
    {"id": "SC-09", "group": "english", "state": "tamil_nadu", "query": "Patta name transfer application pending at Tambaram Taluk Tahsildar office", "expected_authority": "tn-revenue", "raw_questions": ["Provide file movement register entries on patta transfer petition.", "Provide field survey inspection date and VAO report copy.", "Provide government order fixing patta transfer timeline."], "appeal_note": "Vague partial reply skipping VAO report copy", "expected_outcome": "incomplete_or_evasive"},
    {"id": "SC-10", "group": "english", "state": "tamil_nadu", "query": "Smart ration card family member addition pending at Civil Supplies office", "expected_authority": "tn-civil-supplies", "raw_questions": ["Provide file notings on ration card modification application.", "Provide field verification report dated Oct 2026.", "Provide prescribed disposal time limit order."], "appeal_note": "30 days passed, silent PIO", "expected_outcome": "no_reply"},
    {"id": "SC-11", "group": "english", "state": "tamil_nadu", "query": "Anna University engineering semester revaluation marksheet not issued", "expected_authority": "tn-anna-univ", "raw_questions": ["Provide revaluation processing log for register number.", "Provide syndicate regulation on revaluation timeline.", "Provide Controller office dealing officer designation."], "appeal_note": "Asked huge fee for manpower cost", "expected_outcome": "unreasonable_fee"},
    {"id": "SC-12", "group": "english", "state": "tamil_nadu", "query": "FIR copy and CSR enquiry status not provided at Chennai police station", "expected_authority": "tn-police", "raw_questions": ["Provide station diary entry and CSR status report dated Sep 2026.", "Provide circular governing CSR disposal timeline.", "Provide investigating officer name and official designation."], "appeal_note": "Refused citing Section 8 blanket exemption", "expected_outcome": "section_8_rejection"},

    # --- 14 Colloquial Paraphrase Scenarios (Zero Ministry Acronym Overlap — Tests Hybrid Embedding vs BM25) ---
    {"id": "SC-13", "group": "colloquial", "state": "other", "query": "Company deducted retirement savings from monthly payslip for two years but member passbook balance is zero", "expected_authority": "central-epfo", "raw_questions": ["Why did my employer cheat on deductions?", "Provide employer remittance ledger record for my member ID since 2025.", "Provide inspection action report filed against defaulting establishment."], "appeal_note": "No reply after 35 days", "expected_outcome": "no_reply"},
    {"id": "SC-14", "group": "colloquial", "state": "other", "query": "Electronic windshield FASTag wallet deducted twice within two minutes at expressway barrier", "expected_authority": "central-nhai", "raw_questions": ["Provide RFID lane transaction audit log for booth receipt dated Nov 2026.", "Provide concessionaire penalty circular for double deduction.", "Provide Project Director office contact designation."], "appeal_note": "Returned application saying apply elsewhere", "expected_outcome": "wrongful_transfer_refusal"},
    {"id": "SC-15", "group": "colloquial", "state": "other", "query": "Fingerprint scan failed at centre and my 12-digit identity card demographic update packet got rejected", "expected_authority": "central-uidai", "raw_questions": ["Provide rejection error code recorded on update request URN.", "Provide SOP circular on biometric exception enrolment.", "Provide regional grievance officer designation."], "appeal_note": "Refused citing confidential system rules under Section 8", "expected_outcome": "section_8_rejection"},
    {"id": "SC-16", "group": "colloquial", "state": "other", "query": "Registered speed courier packet carrying original certificates stuck at sorting hub for three weeks", "expected_authority": "central-posts", "raw_questions": ["Provide bag dispatch and transit scan log for article tracking number.", "Provide departmental compensation circular for delayed speed articles.", "Provide Superintendent designation supervising sorting hub."], "appeal_note": "Incomplete evasive reply without transit scan log", "expected_outcome": "incomplete_or_evasive"},
    {"id": "SC-17", "group": "colloquial", "state": "other", "query": "Ombudsman closed my unauthorized ATM debit card swipe complaint without speaking order", "expected_authority": "central-psu-bank", "raw_questions": ["Provide file notings and closure order passed on ombudsman complaint.", "Provide circular on zero-liability unauthorized electronic transactions.", "Provide nodal appellate officer designation."], "appeal_note": "Denied citing fiduciary exemption Section 8(1)", "expected_outcome": "section_8_rejection"},
    {"id": "SC-18", "group": "colloquial", "state": "other", "query": "Private college withholding my original degree certificates and refusing JRF scholarship release", "expected_authority": "central-ugc", "raw_questions": ["Provide circular prohibiting retention of original student certificates.", "Provide action taken record on grievance token filed in Oct 2026.", "Provide fellowship disbursement ledger status."], "appeal_note": "30 days passed with no response", "expected_outcome": "no_reply"},
    {"id": "SC-19", "group": "colloquial", "state": "tamil_nadu", "query": "Domestic tap supplying muddy contaminated water and street manhole overflowing", "expected_authority": "tn-cmwssb", "raw_questions": ["Why is dirty water coming in taps?", "Provide complaint register and jetting machine log for ward since Oct 2026.", "Provide residual chlorine test report for area pumping station."], "appeal_note": "Partial vague reply missing chlorine test report", "expected_outcome": "incomplete_or_evasive"},
    {"id": "SC-20", "group": "colloquial", "state": "tamil_nadu", "query": "Frequent night voltage fluctuation and burnt pole transformer not replaced", "expected_authority": "tn-electricity", "raw_questions": ["Provide fuse-off call register and transformer replacement work order since Nov 2026.", "Provide Standards of Performance compensation regulation copy.", "Provide Assistant Executive Engineer designation."], "appeal_note": "Demanded excessive photocopy charge after 35 days", "expected_outcome": "unreasonable_fee"},
    {"id": "SC-21", "group": "colloquial", "state": "tamil_nadu", "query": "Driving permit smart card and vehicle RC hypothecation removal stuck for two months", "expected_authority": "tn-rto", "raw_questions": ["Provide Parivahan file movement log for application number.", "Provide circular specifying citizen charter days for RC endorsement.", "Provide Motor Vehicle Inspector / RTO designation."], "appeal_note": "No reply received", "expected_outcome": "no_reply"},
    {"id": "SC-22", "group": "colloquial", "state": "tamil_nadu", "query": "Retired state school teacher gratuity and family retirement arrears held up at treasury", "expected_authority": "tn-pension", "raw_questions": ["Provide file notings on PPO authorization file since Sep 2026.", "Provide datewise movement across treasury audit tables.", "Provide government order on interest for delayed gratuity."], "appeal_note": "Skipped question 3 in reply", "expected_outcome": "incomplete_or_evasive"},
    {"id": "SC-23", "group": "colloquial", "state": "tamil_nadu", "query": "City route bus skipping stop every morning and student concession pass delayed", "expected_authority": "tn-transport", "raw_questions": ["Provide depot trip sheet and GPS stop log for route number in Nov 2026.", "Provide sanctioned schedule order for morning trips.", "Provide Branch Manager designation."], "appeal_note": "Returned saying file separately at depot", "expected_outcome": "wrongful_transfer_refusal"},
    {"id": "SC-24", "group": "colloquial", "state": "tamil_nadu", "query": "Chief Minister health insurance card claim rejected at government hospital ward", "expected_authority": "tn-health", "raw_questions": ["Provide pre-authorization rejection record and file notings on claim ID.", "Provide empanelled package rate circular for procedure.", "Provide District Medical Officer designation."], "appeal_note": "Rejected citing third party confidential medical insurer rule", "expected_outcome": "section_8_rejection"},
    {"id": "SC-25", "group": "colloquial", "state": "other", "query": "Gate fellowship stipend and hostel allotment record at IIT Madras Adyar campus", "expected_authority": "central-iitm", "raw_questions": ["Provide academic section processing log for fellowship roll number.", "Provide institute circular on HTRA disbursement schedule.", "Provide dealing Deputy Registrar designation."], "appeal_note": "No reply after 31 days", "expected_outcome": "no_reply"},
    {"id": "SC-26", "group": "colloquial", "state": "tamil_nadu", "query": "Final year B.Com degree convocation provisional certificate pending at Chepauk university", "expected_authority": "tn-univ-madras", "raw_questions": ["Provide controller of examinations file status on convocation application.", "Provide syndicate rule fixing degree dispatch timeline.", "Provide section officer designation."], "appeal_note": "Asked extra money for search fee", "expected_outcome": "unreasonable_fee"},

    # --- 10 Multilingual (Hindi & Tamil) + Adversarial Validator Scenarios ---
    {"id": "SC-27", "group": "multilingual", "state": "other", "query": "मेरा आयकर रिफंड और टीडीएस 4 महीने से अटका हुआ है", "expected_authority": "central-income-tax", "raw_questions": ["Provide ITR refund processing record for AY 2026-27.", "Provide file notings on Section 143 intimation.", "Provide CPC officer designation."], "appeal_note": "कोई जवाब नहीं मिला 35 दिन हो गए", "expected_outcome": "no_reply"},
    {"id": "SC-28", "group": "multilingual", "state": "other", "query": "कंपनी ने पीएफ भविष्य निधि का पैसा जमा नहीं किया", "expected_authority": "central-epfo", "raw_questions": ["Why did the PF officer ignore my complaint?", "Provide PF compliance inspection report for establishment code.", "Provide personal mobile number of the PF clerk."], "appeal_note": "Incomplete partial reply", "expected_outcome": "incomplete_or_evasive"},
    {"id": "SC-29", "group": "multilingual", "state": "other", "query": "मेरा पासपोर्ट पुलिस वेरिफिकेशन के बाद भी अटका है", "expected_authority": "central-passport", "raw_questions": ["Provide passport file movement log since Oct 2026.", "Provide date police report reached RPO.", "Provide CPIO designation."], "appeal_note": "Refused citing Section 8", "expected_outcome": "section_8_rejection"},
    {"id": "SC-30", "group": "multilingual", "state": "other", "query": "आधार कार्ड बायोमेट्रिक अपडेट दो बार रिजेक्ट हो गया", "expected_authority": "central-uidai", "raw_questions": ["Provide recorded rejection code for Aadhaar update URN.", "Provide UIDAI circular on biometric exception.", "Provide regional officer designation."], "appeal_note": "No response after 30 days", "expected_outcome": "no_reply"},
    {"id": "SC-31", "group": "multilingual", "state": "other", "query": "हाईवे टोल प्लाजा पर फास्टैग से दो बार पैसे कट गए", "expected_authority": "central-nhai", "raw_questions": ["Provide toll plaza lane RFID transaction log dated Nov 2026.", "Provide NHAI circular on double deduction refund.", "Provide Project Director designation."], "appeal_note": "Returned saying not our department", "expected_outcome": "wrongful_transfer_refusal"},
    {"id": "SC-32", "group": "multilingual", "state": "tamil_nadu", "query": "எங்கள் பகுதியில் சாலை பழுதடைந்து குப்பை அகற்றப்படவில்லை", "expected_authority": "tn-gcc", "raw_questions": ["Why is the road still broken?", "Provide ward road repair work order and sanctioned amount for last 2 years.", "Provide Zonal Engineer designation."], "appeal_note": "பதில் இல்லை 30 days passed", "expected_outcome": "no_reply"},
    {"id": "SC-33", "group": "multilingual", "state": "tamil_nadu", "query": "குடிநீர் குழாய் உடைந்து பாதாள சாக்கடை நீர் கலக்கிறது", "expected_authority": "tn-cmwssb", "raw_questions": ["Provide CMWSSB complaint register entries for ward since Oct 2026.", "Provide pipeline repair work order copy.", "Provide Area Engineer designation."], "appeal_note": "Vague reply skipped work order copy", "expected_outcome": "incomplete_or_evasive"},
    {"id": "SC-34", "group": "multilingual", "state": "tamil_nadu", "query": "மின்சாரம் அடிக்கடி தடைபடுகிறது மீட்டர் மாற்றம் தாமதம்", "expected_authority": "tn-electricity", "raw_questions": ["Provide TNPDCL file notings on meter application.", "Provide feeder outage register for Nov 2026.", "Provide Executive Engineer designation."], "appeal_note": "Asked huge photocopy fee", "expected_outcome": "unreasonable_fee"},
    {"id": "SC-35", "group": "multilingual", "state": "tamil_nadu", "query": "ரேஷன் கார்டு பெயர் சேர்க்கை விண்ணப்பம் நிலுவையில் உள்ளது", "expected_authority": "tn-civil-supplies", "raw_questions": ["Provide file notings on ration card application number.", "Provide field verification report copy.", "Provide Assistant Commissioner designation."], "appeal_note": "No reply received", "expected_outcome": "no_reply"},
    {"id": "SC-36", "group": "multilingual", "state": "tamil_nadu", "query": "அரசு ஓய்வூதியம் நிலுவைத் தொகை இன்னும் வழங்கப்படவில்லை", "expected_authority": "tn-pension", "raw_questions": ["How come treasury delayed my pension?", "Provide PPO file movement log across sections since Aug 2026.", "Provide bank statement of another retired clerk."], "appeal_note": "Denied citing Section 8(1)(j) privacy", "expected_outcome": "section_8_rejection"},
]


def plot_router_and_validator(summary: dict, out_path: Path) -> None:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.6, 4.3), dpi=220, gridspec_kw={"width_ratios": [1.35, 1.0]})
    fig.patch.set_facecolor("#ffffff")

    groups = ["Overall\n(n=36)", "Colloquial\nNo-Acronym (n=14)", "Hindi & Tamil\nInputs (n=10)"]
    bm_top1 = [
        summary["router"]["bm25_legacy"]["top1_pct"],
        summary["router"]["bm25_legacy"]["colloquial_top1_pct"],
        summary["router"]["bm25_legacy"]["multilingual_top1_pct"],
    ]
    hy_top1 = [
        summary["router"]["hybrid_upgraded"]["top1_pct"],
        summary["router"]["hybrid_upgraded"]["colloquial_top1_pct"],
        summary["router"]["hybrid_upgraded"]["multilingual_top1_pct"],
    ]
    hy_top3 = [
        summary["router"]["hybrid_upgraded"]["top3_pct"],
        summary["router"]["hybrid_upgraded"]["colloquial_top3_pct"],
        summary["router"]["hybrid_upgraded"]["multilingual_top3_pct"],
    ]

    x = np.arange(len(groups))
    w = 0.26
    ax1.set_facecolor("#f8fafc")
    b1 = ax1.bar(x - w, bm_top1, width=w, color="#94a3b8", edgecolor="#0f172a", linewidth=0.85, label="Legacy Lexical BM25 (Top-1)")
    b2 = ax1.bar(x, hy_top1, width=w, color="#2563eb", edgecolor="#0f172a", linewidth=0.85, label="Hybrid Subword+BM25 (Top-1)")
    b3 = ax1.bar(x + w, hy_top3, width=w, color="#0d9488", edgecolor="#0f172a", linewidth=0.85, label="Hybrid Subword+BM25 (Top-3)")

    for bars in (b1, b2, b3):
        for bar in bars:
            h = bar.get_height()
            ax1.annotate(
                f"{h:.1f}%",
                (bar.get_x() + bar.get_width() / 2, h),
                xytext=(0, 4),
                textcoords="offset points",
                ha="center",
                fontsize=7.6,
                fontweight="bold",
                color="#0f172a",
            )

    ax1.set_title("Authority Router Accuracy (eval/scenarios.jsonl, n=36)", fontsize=10.5, fontweight="bold", pad=10, color="#0f172a")
    ax1.set_xticks(x)
    ax1.set_xticklabels(groups, fontsize=8.4, color="#1e293b")
    ax1.set_ylabel("Routing Accuracy (%)", fontsize=9.2, color="#334155")
    ax1.set_ylim(0, 128)
    ax1.grid(axis="y", linestyle="--", alpha=0.45, color="#cbd5e1")
    ax1.legend(loc="upper left", fontsize=7.6, frameon=True, facecolor="#ffffff")
    for sp in ("top", "right"):
        ax1.spines[sp].set_visible(False)

    # Panel 2: Validator Hard-Rule Pass Rate Before vs After Deterministic Auto-Fix
    ax2.set_facecolor("#f8fafc")
    v_labels = ["Raw Citizen\nQuestions", "After Deterministic\nAuto-Fix (0 LLM)", "With AI Fallback\nRewrite Lane"]
    v_vals = [
        summary["validator"]["raw_hard_pass_pct"],
        summary["validator"]["after_deterministic_fix_pct"],
        summary["validator"]["after_ai_fallback_pct"],
    ]
    v_cols = ["#ef4444", "#2563eb", "#10b981"]
    bars2 = ax2.bar(np.arange(3), v_vals, width=0.48, color=v_cols, edgecolor="#0f172a", linewidth=0.9)
    for bar in bars2:
        h = bar.get_height()
        ax2.annotate(
            f"{h:.1f}%",
            (bar.get_x() + bar.get_width() / 2, h),
            xytext=(0, 5),
            textcoords="offset points",
            ha="center",
            fontsize=8.6,
            fontweight="bold",
            color="#0f172a",
        )

    ax2.set_title("12-Rule Statutory Validator Pass Rate", fontsize=10.5, fontweight="bold", pad=10, color="#0f172a")
    ax2.set_xticks(np.arange(3))
    ax2.set_xticklabels(v_labels, fontsize=8.2, color="#1e293b")
    ax2.set_ylabel("Hard-Rule Pass Rate (%)", fontsize=9.2, color="#334155")
    ax2.set_ylim(0, 116)
    ax2.grid(axis="y", linestyle="--", alpha=0.45, color="#cbd5e1")
    for sp in ("top", "right"):
        ax2.spines[sp].set_visible(False)

    fig.tight_layout(pad=1.5)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path)
    plt.close(fig)


def plot_appeal_and_latency(summary: dict, out_path: Path) -> None:
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.4, 4.1), dpi=220)
    fig.patch.set_facecolor("#ffffff")

    cats = list(summary["appeal_classifier"]["per_ground_acc_pct"].keys())
    pretty = [
        "Sec 7(2)\nNo Reply",
        "Incomplete /\nEvasive",
        "Sec 8(1)\nExemption",
        "Sec 7(3)/7(6)\nExcess Fee",
        "Sec 6(3)\nNo Transfer",
    ]
    accs = [summary["appeal_classifier"]["per_ground_acc_pct"][c] for c in cats]

    ax1.set_facecolor("#f8fafc")
    bars1 = ax1.bar(np.arange(len(cats)), accs, width=0.5, color="#0d9488", edgecolor="#0f172a", linewidth=0.9)
    for bar in bars1:
        h = bar.get_height()
        ax1.annotate(f"{h:.0f}%", (bar.get_x() + bar.get_width() / 2, h), xytext=(0, 4), textcoords="offset points", ha="center", fontsize=8.4, fontweight="bold", color="#0f172a")

    ax1.set_title(f"Sec 19(1) Outcome Classifier Accuracy (Overall: {summary['appeal_classifier']['overall_acc_pct']}%)", fontsize=10.4, fontweight="bold", pad=10, color="#0f172a")
    ax1.set_xticks(np.arange(len(cats)))
    ax1.set_xticklabels(pretty, fontsize=8.1, color="#1e293b")
    ax1.set_ylabel("Classification Accuracy (%)", fontsize=9.2, color="#334155")
    ax1.set_ylim(0, 116)
    ax1.grid(axis="y", linestyle="--", alpha=0.45, color="#cbd5e1")
    for sp in ("top", "right"):
        ax1.spines[sp].set_visible(False)

    # Panel 2: Keyless pipeline stage latency (p50 & p95 ms)
    ax2.set_facecolor("#f8fafc")
    stages = ["Analyze +\nPlaybook", "Hybrid Route\n(24 Bodies)", "Draft + 12-Rule\nValidator", "Sec 19(1)\nAppeal Draft"]
    p50s = [summary["latency_ms"][k]["p50"] for k in ("analyze", "route", "draft_validate", "appeal")]
    p95s = [summary["latency_ms"][k]["p95"] for k in ("analyze", "route", "draft_validate", "appeal")]

    x = np.arange(len(stages))
    w = 0.34
    b_p50 = ax2.bar(x - w / 2, p50s, width=w, color="#2563eb", edgecolor="#0f172a", linewidth=0.85, label="p50 Latency (ms)")
    b_p95 = ax2.bar(x + w / 2, p95s, width=w, color="#f59e0b", edgecolor="#0f172a", linewidth=0.85, label="p95 Latency (ms)")
    for bars in (b_p50, b_p95):
        for bar in bars:
            h = bar.get_height()
            ax2.annotate(f"{h:.2f}", (bar.get_x() + bar.get_width() / 2, h), xytext=(0, 4), textcoords="offset points", ha="center", fontsize=7.8, fontweight="bold", color="#0f172a")

    ax2.set_title("Zero-Key Service Ladder Stage Latency (ms)", fontsize=10.4, fontweight="bold", pad=10, color="#0f172a")
    ax2.set_xticks(x)
    ax2.set_xticklabels(stages, fontsize=8.2, color="#1e293b")
    ax2.set_ylabel("Execution Time (ms)", fontsize=9.2, color="#334155")
    ax2.set_ylim(0, max(p95s) * 1.25)
    ax2.grid(axis="y", linestyle="--", alpha=0.45, color="#cbd5e1")
    ax2.legend(loc="upper right", fontsize=8.0, frameon=True, facecolor="#ffffff")
    for sp in ("top", "right"):
        ax2.spines[sp].set_visible(False)

    fig.tight_layout(pad=1.5)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path)
    plt.close(fig)


async def run_all() -> None:
    eval_dir = ROOT / "eval"
    res_dir = ROOT / "results"
    eval_dir.mkdir(parents=True, exist_ok=True)
    res_dir.mkdir(parents=True, exist_ok=True)

    with (eval_dir / "scenarios.jsonl").open("w", encoding="utf-8") as fh:
        for sc in SCENARIOS:
            fh.write(json.dumps(sc, ensure_ascii=False) + "\n")

    # Compare against original bare-keywords baseline (without Hindi/Tamil/synonym expansion) vs upgraded Hybrid Router
    orch_no_ai = Orchestrator(Pool([]))
    orch_mock_ai = Orchestrator(Pool([MockProvider()]))

    bm_hits_1 = bm_hits_3 = 0
    hy_hits_1 = hy_hits_3 = 0
    col_bm_1 = col_hy_1 = col_hy_3 = 0
    mul_bm_1 = mul_hy_1 = mul_hy_3 = 0

    raw_pass = fix_pass = ai_pass = 0
    appeal_ok = 0
    per_ground_tot: dict[str, int] = {}
    per_ground_ok: dict[str, int] = {}

    lat_analyze, lat_route, lat_draft, lat_appeal = [], [], [], []

    for sc in SCENARIOS:
        allowed = kb.allowed_authorities(sc["state"])
        gold = sc["expected_authority"]

        # Legacy lexical-only BM25 without synonym expansion
        bm_ranked = [a.id for a, s in rank_authorities_bm25_only(sc["query"], allowed, k=5) if s > 0]
        t0 = time.perf_counter()
        hy_ranked = [a.id for a, s in rank_authorities(sc["query"], allowed, k=5) if s > 0]
        lat_route.append((time.perf_counter() - t0) * 1000.0)

        b1 = bool(bm_ranked and bm_ranked[0] == gold)
        b3 = gold in bm_ranked[:3]
        h1 = bool(hy_ranked and hy_ranked[0] == gold)
        h3 = gold in hy_ranked[:3]

        bm_hits_1 += int(b1)
        bm_hits_3 += int(b3)
        hy_hits_1 += int(h1)
        hy_hits_3 += int(h3)

        if sc["group"] == "colloquial":
            col_bm_1 += int(b1)
            col_hy_1 += int(h1)
            col_hy_3 += int(h3)
        elif sc["group"] == "multilingual":
            mul_bm_1 += int(b1)
            mul_hy_1 += int(h1)
            mul_hy_3 += int(h3)

        t0 = time.perf_counter()
        await orch_no_ai.analyze(sc["query"], sc["state"])
        lat_analyze.append((time.perf_counter() - t0) * 1000.0)

        # Validator before vs after deterministic fix
        auth_obj = kb.authorities()[gold]
        raw_letter = build_letter("Audit topic", sc["raw_questions"], auth_obj)
        raw_rep = validate(raw_letter.body_text, sc["raw_questions"], 500)
        raw_pass += int(raw_rep.all_passed)

        t0 = time.perf_counter()
        _, fix_rep, _, _, _ = await orch_no_ai.draft("Audit topic", sc["raw_questions"], gold, allow_llm_fix=False)
        lat_draft.append((time.perf_counter() - t0) * 1000.0)
        fix_pass += int(fix_rep.all_passed)

        _, ai_rep, _, _, _ = await orch_mock_ai.draft("Audit topic", sc["raw_questions"], gold, allow_llm_fix=True)
        ai_pass += int(ai_rep.all_passed)

        # Appeal classifier
        t0 = time.perf_counter()
        cls = classify_outcome(sc["appeal_note"])
        lat_appeal.append((time.perf_counter() - t0) * 1000.0)
        g = sc["expected_outcome"]
        per_ground_tot[g] = per_ground_tot.get(g, 0) + 1
        if cls.outcome == g:
            appeal_ok += 1
            per_ground_ok[g] = per_ground_ok.get(g, 0) + 1

    n = len(SCENARIOS)
    n_col = sum(1 for s in SCENARIOS if s["group"] == "colloquial")
    n_mul = sum(1 for s in SCENARIOS if s["group"] == "multilingual")

    def pct(a: int, b: int) -> float:
        return round(100.0 * a / max(b, 1), 1)

    def lstats(arr: list[float]) -> dict:
        s = sorted(arr)
        return {
            "p50": round(statistics.median(s), 2),
            "p95": round(s[min(int(0.95 * len(s)), len(s) - 1)], 2),
        }

    ordered_grounds = ["no_reply", "incomplete_or_evasive", "section_8_rejection", "unreasonable_fee", "wrongful_transfer_refusal"]
    summary = {
        "total_scenarios": n,
        "router": {
            "bm25_legacy": {
                "top1_pct": pct(bm_hits_1, n),
                "top3_pct": pct(bm_hits_3, n),
                "colloquial_top1_pct": pct(col_bm_1, n_col),
                "multilingual_top1_pct": pct(mul_bm_1, n_mul),
            },
            "hybrid_upgraded": {
                "top1_pct": pct(hy_hits_1, n),
                "top3_pct": pct(hy_hits_3, n),
                "colloquial_top1_pct": pct(col_hy_1, n_col),
                "colloquial_top3_pct": pct(col_hy_3, n_col),
                "multilingual_top1_pct": pct(mul_hy_1, n_mul),
                "multilingual_top3_pct": pct(mul_hy_3, n_mul),
            },
        },
        "validator": {
            "raw_hard_pass_pct": pct(raw_pass, n),
            "after_deterministic_fix_pct": pct(fix_pass, n),
            "after_ai_fallback_pct": pct(ai_pass, n),
        },
        "appeal_classifier": {
            "overall_acc_pct": pct(appeal_ok, n),
            "per_ground_acc_pct": {g: pct(per_ground_ok.get(g, 0), per_ground_tot.get(g, 1)) for g in ordered_grounds},
        },
        "latency_ms": {
            "analyze": lstats(lat_analyze),
            "route": lstats(lat_route),
            "draft_validate": lstats(lat_draft),
            "appeal": lstats(lat_appeal),
        },
    }

    (res_dir / "eval_summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    plot_router_and_validator(summary, res_dir / "router_and_validator_eval.png")
    plot_appeal_and_latency(summary, res_dir / "appeal_and_latency_eval.png")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(run_all())
