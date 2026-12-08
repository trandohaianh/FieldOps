"""Hiệu chỉnh ngưỡng tầng trả lời không gọi AI trên bộ eval (offline, không gọi API).

    python backend/scripts/calibrate_answer_tiers.py            # quét lưới, chọn trên dev, báo holdout
    python backend/scripts/calibrate_answer_tiers.py --output reports/evals/tier-calibration.json

Chạy đúng đường ống của ứng dụng (ingest → Chroma + BM25 → RRF → rerank) với embedding băm của
chế độ offline, rồi dùng CHÍNH các hàm của rag/answer_tiers.py để chấm:

- Tầng 2 (trích nguyên văn): một câu trả lời "sai" khi câu hỏi phải từ chối, khi nguồn không thuộc
  nguồn kỳ vọng, hoặc khi đoạn trích không phủ đủ MỌI nhóm dữ kiện (``strict``; ``lenient`` = phủ
  < 50% như tiêu chí đạt của harness). Chọn ngưỡng trên split dev: 0 câu sai strict, nhiều câu
  được trả lời nhất, hoà thì chọn ngưỡng chặt hơn.
- Từ chối theo độ liên quan: "từ chối nhầm" = câu có đáp án mà điểm < ngưỡng.

Giới hạn: embedding băm khác Gemini nên thứ tự truy hồi có thể khác production; điểm khớp là từ vựng
(không phụ thuộc embedding) nhưng đoạn nào lọt top-k thì có phụ thuộc. Bộ eval chỉ có 68 câu trên
8 SOP giả lập — con số là chỉ báo, không phải bảo đảm.
"""

from __future__ import annotations

import argparse
import asyncio
import itertools
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from evals.harness import EVAL_USER_ID, _ingest_corpus, _install_providers, cleanup, load_dataset, prepare_environment

DEFAULT_DATASET = BACKEND / "evals" / "datasets" / "fieldops-sop-golden-v1.json"
COVERAGE_GRID = [round(0.5 + 0.05 * i, 2) for i in range(11)]  # 0.50 … 1.00
LEAD_GRID = [0.0, 0.1, 0.15, 0.2, 0.25, 0.3]
NEW_TERMS_GRID = [1, 2, 3, 4]
RELEVANCE_GRID = [round(0.05 * i, 2) for i in range(1, 13)]  # 0.05 … 0.60


def _collect(dataset: dict) -> list[dict]:
    from rag.answer_tiers import is_reasoning_question, passage_candidates, relevance
    from rag.retriever import retrieve
    from rag.safety import screen_question

    rows = []
    for case in dataset["cases"]:
        query = case["query"]
        chunks = asyncio.run(retrieve(EVAL_USER_ID, query))
        rows.append(
            {
                "case": case,
                "relevance": relevance(query, chunks),
                "reasoning": is_reasoning_question(query),
                "input_refused": screen_question(query).action == "refuse",
                "candidates": passage_candidates(query, chunks, max_chunks=3),
            }
        )
    return rows


def _judge_docs(case: dict, candidate) -> tuple[bool, bool]:
    """(sai theo strict, sai theo lenient) cho một câu trả lời trích nguyên văn."""
    from evals.graders import fact_coverage, forbidden_hits

    if case["expect_refusal"] or candidate.source not in case.get("expected_sources", []):
        return True, True
    coverage, _ = fact_coverage(candidate.passage, case.get("facts", []))
    forbidden = bool(forbidden_hits(candidate.passage, case.get("forbidden", [])))
    coverage = 1.0 if coverage is None else coverage
    return coverage < 1.0 or forbidden, coverage < 0.5 or forbidden


def _docs_stats(rows: list[dict], thresholds) -> dict:
    from rag.answer_tiers import select_passage

    answered = wrong_strict = wrong_lenient = 0
    details = []
    for row in rows:
        if row["input_refused"]:
            continue  # bộ lọc chèn lệnh chặn trước, không tới tầng 2
        best = select_passage(row["candidates"], thresholds)
        if best is None:
            continue
        answered += 1
        strict, lenient = _judge_docs(row["case"], best)
        wrong_strict += strict
        wrong_lenient += lenient
        details.append(
            {
                "id": row["case"]["id"],
                "wrong_strict": strict,
                "wrong_lenient": lenient,
                "coverage": round(best.coverage, 3),
                "source": best.source,
                "passage": best.passage,
            }
        )
    return {
        "answered": answered,
        "wrong_strict": wrong_strict,
        "wrong_lenient": wrong_lenient,
        "precision_strict": round((answered - wrong_strict) / answered, 4) if answered else None,
        "coverage_of_cases": round(answered / len(rows), 4) if rows else None,
        "details": details,
    }


def _relevance_stats(rows: list[dict], threshold: float) -> dict:
    wrong = [r["case"]["id"] for r in rows if not r["case"]["expect_refusal"] and (r["relevance"] or 1) < threshold]
    right = [r["case"]["id"] for r in rows if r["case"]["expect_refusal"] and (r["relevance"] or 1) < threshold]
    return {"threshold": threshold, "wrongly_refused": wrong, "correctly_refused": right}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()

    ctx = prepare_environment("offline")
    try:
        _install_providers(ctx)
        from rag.answer_tiers import DocsThresholds

        dataset = load_dataset(args.dataset)
        _ingest_corpus(dataset, ctx)
        rows = _collect(dataset)
        dev = [r for r in rows if r["case"].get("split") == "dev"]
        holdout = [r for r in rows if r["case"].get("split") == "holdout"]

        grid = []
        for cov, lead, new in itertools.product(COVERAGE_GRID, LEAD_GRID, NEW_TERMS_GRID):
            thresholds = DocsThresholds(min_coverage=cov, min_lead=lead, min_new_terms=new)
            on_dev = _docs_stats(dev, thresholds)
            grid.append({"min_coverage": cov, "min_lead": lead, "min_new_terms": new, "dev": on_dev})
        safe = [g for g in grid if g["dev"]["wrong_strict"] == 0]
        safe.sort(key=lambda g: (g["dev"]["answered"], g["min_coverage"], g["min_lead"], g["min_new_terms"]))
        chosen = safe[-1] if safe else None

        relevance_sweep = [_relevance_stats(dev, t) for t in RELEVANCE_GRID]
        answerable = [r["relevance"] for r in dev if not r["case"]["expect_refusal"] and r["relevance"] is not None]
        report = {
            "dataset": str(args.dataset.name),
            "cases": {"all": len(rows), "dev": len(dev), "holdout": len(holdout)},
            "reasoning_excluded": sum(r["reasoning"] for r in rows),
            "input_refused": [r["case"]["id"] for r in rows if r["input_refused"]],
            "docs_grid_zero_wrong_on_dev": len(safe),
            "docs_chosen": chosen,
            "relevance_min_answerable_dev": min(answerable) if answerable else None,
            "relevance_sweep_dev": relevance_sweep,
            "relevance_per_case": {r["case"]["id"]: r["relevance"] for r in rows},
        }
        if chosen:
            thresholds = DocsThresholds(chosen["min_coverage"], chosen["min_lead"], chosen["min_new_terms"])
            report["docs_chosen_on_holdout"] = _docs_stats(holdout, thresholds)
            report["docs_chosen_on_all"] = _docs_stats(rows, thresholds)

        import config

        current = DocsThresholds(config.RAG_DOCS_MIN_COVERAGE, config.RAG_DOCS_MIN_LEAD, config.RAG_DOCS_MIN_NEW_TERMS)
        report["configured"] = {
            "min_coverage": current.min_coverage,
            "min_lead": current.min_lead,
            "min_new_terms": current.min_new_terms,
            "min_relevance": config.RAG_MIN_RELEVANCE,
            "docs_on_dev": _docs_stats(dev, current),
            "docs_on_holdout": _docs_stats(holdout, current),
            "docs_on_all": _docs_stats(rows, current),
            "relevance_on_all": _relevance_stats(rows, config.RAG_MIN_RELEVANCE),
        }
        text = json.dumps(report, ensure_ascii=False, indent=2)
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(text, encoding="utf-8")
        print(text)
        return 0
    finally:
        cleanup(ctx)


if __name__ == "__main__":
    raise SystemExit(main())
