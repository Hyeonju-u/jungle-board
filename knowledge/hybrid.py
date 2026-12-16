"""벡터 검색과 BM25 검색을 RRF로 합친다.

RRF(Reciprocal Rank Fusion): 두 검색의 점수는 척도가 달라 더할 수 없으므로
점수 대신 "몇 등인가"만 써서 합친다.  rrf(d) = Σ 1 / (K + rank_i(d))
"""
import rag
from knowledge.bm25_index import bm25_search, build_index

RRF_K = 60
CANDIDATES = 10       # 각 검색에서 가져올 후보 수
ALL_CHUNKS = 10_000   # rag.search()에서 조각 전체를 받기 위한 큰 수


def vector_search(question: str, max_post_id: int | None = None) -> list[dict]:
    """rag.search()를 그대로 써서 글별 최고 코사인 점수를 구한다. 점수 높은 순, 전체 글."""
    seen, results = set(), []
    for r in rag.search(question, k=ALL_CHUNKS):
        post_id = r["post_id"]
        if post_id not in seen and (max_post_id is None or post_id <= max_post_id):
            seen.add(post_id)
            results.append({**r, "score": float(r["score"])})
    return results


def hybrid_search(question: str, k: int = 3, tokenizer: str = "char_bigram",
                  max_post_id: int | None = None, index: dict | None = None) -> list[dict]:
    """rag.search()와 같은 모양의 결과에 bm25, rrf, vector_rank, bm25_rank, match_ratio를 더해 돌려준다.

    index를 미리 만들어 넘기면 질문마다 색인을 다시 만들지 않는다.
    """
    index = index or build_index(tokenizer, max_post_id)
    everything = vector_search(question, max_post_id)
    cosine_of = {r["post_id"]: r for r in everything}  # 후보 밖의 글도 코사인 점수를 알 수 있게

    merged = {}

    def entry(post_id):
        if post_id not in merged:
            base = cosine_of[post_id]
            merged[post_id] = {
                "post_id": post_id, "title": base["title"], "chunk_text": base["chunk_text"],
                "score": base["score"], "bm25": None, "rrf": 0.0,
                "vector_rank": None, "bm25_rank": None, "match_ratio": 0.0,
            }
        return merged[post_id]

    for rank, r in enumerate(everything[:CANDIDATES], start=1):  # 순위는 1부터
        item = entry(r["post_id"])
        item["vector_rank"] = rank
        item["rrf"] += 1 / (RRF_K + rank)

    for rank, r in enumerate(bm25_search(index, question, CANDIDATES), start=1):
        item = entry(r["post_id"])
        item["bm25_rank"] = rank
        item["bm25"] = r["bm25"]
        item["match_ratio"] = r["match_ratio"]
        item["rrf"] += 1 / (RRF_K + rank)

    # rrf가 같으면 코사인 점수가 높은 쪽을 앞에 둔다
    return sorted(merged.values(), key=lambda r: (r["rrf"], r["score"]), reverse=True)[:k]
