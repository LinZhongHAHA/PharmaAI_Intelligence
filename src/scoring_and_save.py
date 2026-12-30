"""
PharmaAI Intelligence - scoring, gating and persistence utilities.

Reusable logic used by the daily PharmaAI Intelligence runs:
  * weighted 0-100 scoring (weights from Config/ranking_rules.json)
  * selection gates (final>=75, Verified, relevance>=70, evidence>=70, max 5/day)
  * source-priority ordering (Tier 1 China gov policy > Tier 2 intl regulators > Tier 3 > Tier 4)
  * append-only History updates and non-overwriting Reports / Structured_Data / Logs output
  * QA check that every event's source_url is linked in the report

News collection is done by the agent via web search; this module never fetches
web content and never creates events.
"""
import csv
import json
import os
from datetime import datetime

BASE_DIR = os.environ.get(
    "PHARMAAI_BASE_DIR",
    "/Workspace/Users/lin.zhong@pfizer.com/AI news/PharmaAI_Intelligence",
)

SCORE_FIELDS = {
    "pharmaceutical_relevance": "score_pharma_relevance",
    "evidence_quality": "score_evidence_quality",
    "business_impact": "score_business_impact",
    "regulatory_significance": "score_regulatory_significance",
    "innovation": "score_innovation",
    "cross_functional_impact": "score_cross_functional",
}

CSV_FIELDS = [
    "report_date", "event_id", "news_title_en", "news_title_cn", "publisher", "source_url",
    "supporting_source_urls", "publication_date", "collection_date", "discovery_layer",
    "collection_method", "source_priority_tier", "verification_status", "company_name",
    "regulatory_body", "news_category", "impacted_functions", "use_case", "what_happened",
    "why_it_matters", "business_process_impact", "implementation_maturity", "maturity_evidence",
    "regulatory_document_status", "evidence_type", "evidence_quality", "data_challenges",
    "governance_challenges", "recommended_actions", "uncertainty",
    "score_pharma_relevance", "score_evidence_quality", "score_business_impact",
    "score_regulatory_significance", "score_innovation", "score_cross_functional",
    "final_score", "daily_rank", "selected", "status", "screen_reason",
]


def _path(*parts):
    return os.path.join(BASE_DIR, *parts)


def ensure_dirs():
    for d in ["Config", "History", "Reports", "Structured_Data", "Logs"]:
        os.makedirs(_path(d), exist_ok=True)


def load_json(rel_path, default):
    p = _path(rel_path)
    if not os.path.exists(p):
        return default
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def save_json(rel_path, obj):
    with open(_path(rel_path), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def load_rules():
    return load_json("Config/ranking_rules.json", {})


def final_score(event, weights):
    """Weighted 0-100 score; weights keyed by ranking_rules.json names."""
    total = sum(weights[k] * float(event.get(SCORE_FIELDS[k], 0)) for k in weights)
    return round(total, 1)


def passes_gates(event, gates):
    return (
        event["final_score"] >= gates["final_score_min"]
        and event.get("verification_status") == gates["verification_status"]
        and event.get("score_pharma_relevance", 0) >= gates["pharmaceutical_relevance_min"]
        and event.get("score_evidence_quality", 0) >= gates["evidence_quality_min"]
    )


def score_and_select(events, rules=None):
    """Compute scores, apply gates, rank Tier first then score. Mutates and returns events.

    Events with status other than "candidate" (e.g. "out_of_window", "duplicate")
    are scored but never selected.
    """
    rules = rules or load_rules()
    weights, gates = rules["weights"], rules["gates"]
    max_items = rules.get("max_daily_items", 5)
    for e in events:
        e.setdefault("status", "candidate")
        e.setdefault("source_priority_tier", 4)
        e["evidence_quality"] = e.get("score_evidence_quality")
        e["final_score"] = final_score(e, weights)
        e["selected"] = False
        e["daily_rank"] = None
    eligible = [e for e in events if e["status"] == "candidate" and passes_gates(e, gates)]
    eligible.sort(key=lambda e: (e["source_priority_tier"], -e["final_score"]))
    for rank, e in enumerate(eligible[:max_items], start=1):
        e.update(selected=True, daily_rank=rank, status="selected")
    for e in events:
        if e["status"] == "candidate":
            e["status"] = "screened_out"
    return events


def dedup_against_history(events, history):
    """Split events into (kept, duplicates) by event_id / source_url already in History.

    An event flagged substantive_update=True is kept even if previously seen.
    """
    seen_ids = {h["event_id"] for h in history.get("events", [])}
    seen_urls = {h.get("source_url") for h in history.get("events", []) if h.get("source_url")}
    kept, dups = [], []
    for e in events:
        seen = e["event_id"] in seen_ids or e.get("source_url") in seen_urls
        (dups if seen and not e.get("substantive_update") else kept).append(e)
    return kept, dups


def append_history(events, report_date, run_label=""):
    """Append-only History update; existing records are never deleted or modified."""
    h = load_json("History/processed_news_history.json", {"version": "1.0", "events": []})
    ids = {x["event_id"] for x in h["events"]}
    for e in events:
        if e["event_id"] in ids:
            continue
        h["events"].append({
            "event_id": e["event_id"],
            "source_url": e.get("source_url"),
            "publication_date": e.get("publication_date"),
            "first_reported": report_date if e.get("selected") else None,
            "status": e.get("status"),
            "final_score": e.get("final_score"),
            "source_priority_tier": e.get("source_priority_tier"),
            "evaluated_on": f"{report_date} {run_label}".strip(),
        })
    h["last_updated"] = datetime.now().astimezone().isoformat(timespec="minutes")
    save_json("History/processed_news_history.json", h)
    return len(h["events"])


def _unique(rel_path):
    """Return a non-existing path (adding _run2, _run3, ...) so earlier outputs are kept."""
    root, ext = os.path.splitext(rel_path)
    candidate, n = rel_path, 2
    while os.path.exists(_path(candidate)):
        candidate, n = f"{root}_run{n}{ext}", n + 1
    return candidate


def save_outputs(report_md, events, report_date, log, extra=None):
    """Write report, structured JSON/CSV and run log without overwriting prior runs."""
    ensure_dirs()
    rp = _unique(f"Reports/PharmaAI_Intelligence_{report_date}.md")
    jp = _unique(f"Structured_Data/PharmaAI_Intelligence_Data_{report_date}.json")
    cp = jp[:-5] + ".csv"
    lp = _unique(f"Logs/run_log_{report_date}.json")
    with open(_path(rp), "w", encoding="utf-8") as f:
        f.write(report_md)
    payload = {"report_date": report_date,
               "selected_count": sum(bool(e.get("selected")) for e in events),
               "events": events}
    if extra:
        payload.update(extra)
    save_json(jp, payload)
    with open(_path(cp), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=CSV_FIELDS, extrasaction="ignore")
        w.writeheader()
        w.writerows(events)
    save_json(lp, dict(log, files_written=[rp, jp, cp, "History/processed_news_history.json (appended)"]))
    return {"report": rp, "json": jp, "csv": cp, "log": lp}


def check_links(report_md, events):
    """QA: return event_ids whose source_url is not linked as [title](url) in the report."""
    return [e["event_id"] for e in events
            if e.get("source_url") and f"]({e['source_url']})" not in report_md]
