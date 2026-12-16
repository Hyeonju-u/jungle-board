"""vector_rerank 결과 JSON으로 코사인과 리랭커의 점수 분리도를 출력한다.

실행: python -m eval.separation eval/results/vector_rerank_<시각>.json
임계값을 고르거나 그 정확도를 계산하지 않는다 (같은 데이터로 고르면 과적합).
"""
import json
import statistics
import sys


def top1(detail, key):
    return max(detail["candidates"], key=lambda c: c[key])


def mark(detail, post_id):
    if not detail["should_answer"]:
        return "해당 없음"
    return "O" if post_id in detail["expected_post_ids"] else "X"


def main():
    report = json.load(open(sys.argv[1], encoding="utf-8"))
    details = report["details"]

    print("| id | type | should_answer | 1위 글(코사인) | 1위 코사인 | 1위 글(리랭커) | 1위 리랭커 점수 "
          "| 코사인 1위 정답 | 리랭커 1위 정답 |\n|" + "---|" * 9)
    for d in details:
        c, r = top1(d, "score"), top1(d, "rerank_score")
        print(f"| {d['id']} | {d['type']} | {str(d['should_answer']).lower()} | {c['post_id']} | {c['score']:.4f} "
              f"| {r['post_id']} | {r['rerank_score']:.4f} | {mark(d, c['post_id'])} | {mark(d, r['post_id'])} |")

    for label, key in (("코사인", "score"), ("리랭커", "rerank_score")):
        rows = [(d["id"], d["should_answer"], top1(d, key)[key]) for d in details]
        low_id, _, low = min((x for x in rows if x[1]), key=lambda x: x[2])
        high_id, _, high = max((x for x in rows if not x[1]), key=lambda x: x[2])
        print(f"\n[{label}] 답 있는 질문 최저 {low:.6f} ({low_id}) / 답 없는 질문 최고 {high:.6f} ({high_id})"
              f" → {'분리됨' if low > high else '겹침'}, 간격 {low - high:+.6f}")
        if low <= high:
            print("  겹치는 답 있는 문항:", [f"{i} {s:.6f}" for i, a, s in rows if a and s <= high])
            print("  겹치는 답 없는 문항:", [f"{i} {s:.6f}" for i, a, s in rows if not a and s >= low])

    for label, key in (("코사인", "score"), ("리랭커", "rerank_score")):
        rows = [(d["should_answer"], top1(d, key)[key]) for d in details]
        pos, neg = [s for a, s in rows if a], [s for a, s in rows if not a]
        print(f"[{label}] 순서가 뒤집힌 (답 있음, 답 없음) 쌍: {sum(p <= n for p in pos for n in neg)}/{len(pos) * len(neg)}")

    print("\n[1위가 바뀐 문항]")
    for d in details:
        before, after = top1(d, "score")["post_id"], top1(d, "rerank_score")["post_id"]
        if before != after:
            print(f"  {d['id']}: {before} → {after} (정답 {d['expected_post_ids']})")

    answerable = [d for d in details if d["should_answer"]]
    for label, key in (("벡터", "score"), ("리랭커", "rerank_score")):
        ranks = []
        for d in answerable:
            top = sorted(d["candidates"], key=lambda c: c[key], reverse=True)[:3]
            ranks.append(next((i for i, c in enumerate(top, 1) if c["post_id"] in d["expected_post_ids"]), None))
        print(f"\n[거절 없이 순위만, {label}] hit@3 {sum(r is not None for r in ranks) / len(ranks):.3f}"
              f" / MRR {sum(1 / r for r in ranks if r) / len(ranks):.3f}")

    times = [d["rerank_ms"] for d in details]
    print(f"\n[지연] 모델 로드 {report['model_load_s']}초 / 질문당 리랭크 평균 {statistics.mean(times):.1f}ms,"
          f" 중앙값 {statistics.median(times):.1f}ms, 최소 {min(times):.1f}ms, 최대 {max(times):.1f}ms")


if __name__ == "__main__":
    main()
