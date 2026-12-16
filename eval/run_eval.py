"""검색 평가 하네스.

실행: python -m eval.run_eval                      (모든 설정)
      python -m eval.run_eval --config hybrid_bigram  (하나만)

LLM 생성 없이 "검색 + 거절 판단"만 측정한다.
"""
import argparse
import importlib.util
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import requests

import rag
from knowledge.bm25_index import bm25_search, build_index
from knowledge.hybrid import CANDIDATES, RRF_K, hybrid_search, vector_search
from llm import embed

# 평가에서 검색 대상은 시드 글(post_id 1~30)과 그 청크뿐이다.
# 31번 이후 글은 벡터 후보와 BM25 색인 모두에서 뺀다.
EVAL_MAX_POST_ID = 30

TOP_K = 3
MIN_SCORE = rag.MIN_SCORE  # 코사인 거절 기준 (v1과 동일)
# BM25 거절 기준: 질의 토큰 중 이 비율 이상이 문서에 있어야 통과.
# 주의: 이 값을 골든셋 결과를 보고 고르면 같은 데이터로 튜닝하고 평가하는 것이다.
BM25_MATCH_MIN = 0.5

EVAL_DIR = Path(__file__).resolve().parent
TYPES = ["normal", "short_keyword", "paraphrase"]

# 설정명 -> (검색 방식, 토크나이저, 거절 규칙)
CONFIGS = {
    "vector": ("vector", None, "cosine_only"),
    "bm25_ws": ("bm25", "whitespace", "bm25_only"),
    "bm25_bigram": ("bm25", "char_bigram", "bm25_only"),
    "hybrid_ws": ("hybrid", "whitespace", "cosine_or_bm25"),
    "hybrid_bigram": ("hybrid", "char_bigram", "cosine_or_bm25"),
    "hybrid_bigram_strict": ("hybrid", "char_bigram", "cosine_only"),
}
if importlib.util.find_spec("kiwipiepy"):  # 선택 설치
    CONFIGS["hybrid_kiwi"] = ("hybrid", "kiwi", "cosine_or_bm25")
if importlib.util.find_spec("sentence_transformers"):  # 선택 설치
    # 거절 규칙 없음(None): 리랭커 점수의 기준값은 정하지 않고 eval/separation.py로 분리도만 본다
    CONFIGS["vector_rerank"] = ("rerank", None, None)


def is_accepted(rule: str, results: list[dict]) -> bool:
    """top 결과 중 하나라도 기준을 넘으면 답한다(통과). 아니면 거절."""
    cosine = any(r.get("score", 0) >= MIN_SCORE for r in results)
    keyword = any(r.get("match_ratio", 0) >= BM25_MATCH_MIN for r in results)
    if rule == "cosine_only":
        return cosine
    if rule == "bm25_only":
        return keyword
    return cosine or keyword  # cosine_or_bm25


def make_searcher(kind: str, tokenizer: str | None):
    """질문 -> 상위 TOP_K 결과를 돌려주는 함수. BM25 색인은 여기서 한 번만 만든다."""
    if kind == "rerank":  # 리랭크 시간을 따로 재려고 evaluate()에서 나머지를 처리한다
        return lambda q: vector_search(q, EVAL_MAX_POST_ID)[:CANDIDATES]
    if kind == "vector":
        return lambda q: vector_search(q, EVAL_MAX_POST_ID)[:TOP_K]
    index = build_index(tokenizer, EVAL_MAX_POST_ID)
    if kind == "bm25":
        return lambda q: bm25_search(index, q, TOP_K)
    return lambda q: hybrid_search(q, TOP_K, tokenizer, EVAL_MAX_POST_ID, index)


def evaluate(name: str, golden: list[dict]) -> dict:
    kind, tokenizer, rule = CONFIGS[name]
    search = make_searcher(kind, tokenizer)
    warmup = search("준비 운동")  # 첫 호출의 모델·분석기 로딩 시간은 지연에서 뺀다
    model_load_s = None
    if kind == "rerank":
        from knowledge.rerank import load_model, rerank

        started = time.perf_counter()
        load_model()
        model_load_s = round(time.perf_counter() - started, 1)
        rerank("준비 운동", warmup)

    details = []
    for item in golden:
        started = time.perf_counter()
        results = search(item["question"])
        extra = {}
        if kind == "rerank":
            rerank_started = time.perf_counter()
            ranked = rerank(item["question"], results)
            extra["rerank_ms"] = round((time.perf_counter() - rerank_started) * 1000, 1)
            extra["candidates"] = [
                {"post_id": r["post_id"], "score": round(r["score"], 4),
                 "rerank_score": round(r["rerank_score"], 6)} for r in ranked]
            results = ranked[:TOP_K]
        latency = (time.perf_counter() - started) * 1000

        accepted = True if rule is None else is_accepted(rule, results)
        expected = set(item["expected_post_ids"])
        # 첫 정답 글의 순위 (top 3 안에 없으면 None)
        rank = next((i for i, r in enumerate(results, 1) if r["post_id"] in expected), None)
        correct = (accepted and rank is not None) if item["should_answer"] else not accepted
        if rule is None and not item["should_answer"]:
            correct = None  # 거절을 판단하지 않는다
        details.append({
            "id": item["id"], "type": item["type"], "question": item["question"],
            "should_answer": item["should_answer"], "expected_post_ids": item["expected_post_ids"],
            "accepted": accepted, "first_correct_rank": rank, "correct": correct,
            "latency_ms": round(latency, 1),
            "results": [
                {key: (round(value, 4) if isinstance(value, float) else value)
                 for key, value in r.items() if key not in ("chunk_text", "title")}
                for r in results
            ],
            **extra,
        })

    answerable = [d for d in details if d["should_answer"]]
    unanswerable = [d for d in details if not d["should_answer"]]

    def hit(rows):
        return sum(d["correct"] for d in rows) / len(rows)

    metrics = {
        "hit@3": hit(answerable),
        # 거절해서 아무것도 못 보여준 질문은 0점
        "MRR": sum(1 / d["first_correct_rank"] for d in answerable
                   if d["accepted"] and d["first_correct_rank"]) / len(answerable),
        "refusal_acc": None if rule is None else sum(d["correct"] for d in unanswerable) / len(unanswerable),
        "false_refusal": None if rule is None else sum(not d["accepted"] for d in answerable),
        # 참고: 거절 판단을 빼고 순위만 본 값
        "rank_hit@3": sum(d["first_correct_rank"] is not None for d in answerable) / len(answerable),
        "latency_ms": sum(d["latency_ms"] for d in details) / len(details),
    }
    for type_name in TYPES:
        metrics[f"hit@3_{type_name}"] = hit([d for d in answerable if d["type"] == type_name])

    return {
        "config": name, "search": kind, "tokenizer": tokenizer, "rule": rule,
        "settings": {"top_k": TOP_K, "min_score": MIN_SCORE, "bm25_match_min": BM25_MATCH_MIN,
                     "rrf_k": RRF_K, "eval_max_post_id": EVAL_MAX_POST_ID},
        "metrics": {key: None if value is None else round(value, 3) for key, value in metrics.items()},
        **({} if model_load_s is None else {"model_load_s": model_load_s, "candidates_k": CANDIDATES}),
        "details": details,
    }


def markdown_table(reports: list[dict]) -> str:
    columns = ["hit@3", "MRR", "refusal_acc", "false_refusal", "rank_hit@3",
               "hit@3_normal", "hit@3_short_keyword", "hit@3_paraphrase", "latency_ms"]
    lines = ["| 설정 | " + " | ".join(columns) + " |", "|" + "---|" * (len(columns) + 1)]
    for report in reports:
        cells = ["-" if report["metrics"][c] is None else str(report["metrics"][c]) for c in columns]
        lines.append(f"| {report['config']} | " + " | ".join(cells) + " |")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--config", choices=list(CONFIGS))
    chosen = parser.parse_args().config
    names = [chosen] if chosen else list(CONFIGS)

    golden = json.loads((EVAL_DIR / "golden.json").read_text(encoding="utf-8"))

    if any(CONFIGS[n][0] != "bm25" for n in names):
        try:
            embed(["연결 확인"])
        except requests.RequestException as e:
            sys.exit(f"Ollama에 연결할 수 없습니다. 실행 중인지 확인하세요 ({type(e).__name__})")

    results_dir = EVAL_DIR / "results"
    results_dir.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M")

    reports = []
    for name in names:
        report = evaluate(name, golden)
        path = results_dir / f"{name}_{stamp}.json"
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        reports.append(report)

    print(markdown_table(reports))
    print(f"\n결과 저장: {results_dir}/<설정>_{stamp}.json")


if __name__ == "__main__":
    main()
