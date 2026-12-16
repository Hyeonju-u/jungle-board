"""BM25(키워드) 검색. 벡터 검색과 같은 단위(chunks 테이블의 조각)를 색인한다."""
import re

from rank_bm25 import BM25Okapi

from db import get_all_chunks


# ---------- 토큰화: 글을 어떤 단위로 쪼개 비교할지 ----------

def _clean(text: str) -> str:
    """소문자로 바꾸고 특수문자는 공백으로 바꾼다."""
    return re.sub(r"[^\w\s]|_", " ", text.lower())


def whitespace_tokenize(text: str) -> list[str]:
    return _clean(text).split()


def char_bigram_tokenize(text: str) -> list[str]:
    """공백을 없애고 2글자씩. 예: "키보드를" -> 키보, 보드, 드를 (조사가 붙어도 일부가 겹친다)"""
    joined = "".join(_clean(text).split())
    if len(joined) < 2:
        return [joined] if joined else []
    return [joined[i:i + 2] for i in range(len(joined) - 1)]


_kiwi = None  # 형태소 분석기는 만드는 데 시간이 걸려서 처음 쓸 때 한 번만 만든다


def kiwi_tokenize(text: str) -> list[str]:
    """형태소 분석 후 명사·동사·형용사 어간과 영문·숫자만 남긴다."""
    global _kiwi
    if _kiwi is None:
        from kiwipiepy import Kiwi  # 선택 의존성
        _kiwi = Kiwi()
    keep = ("NN", "VV", "VA", "SL", "SN")
    return [t.form.lower() for t in _kiwi.tokenize(text) if t.tag.startswith(keep)]


TOKENIZERS = {
    "whitespace": whitespace_tokenize,
    "char_bigram": char_bigram_tokenize,
    "kiwi": kiwi_tokenize,
}


# ---------- 색인과 검색 ----------

def build_index(tokenizer_name: str, max_post_id: int | None = None) -> dict:
    """보이는 글의 조각으로 BM25 색인을 만든다.

    max_post_id를 주면 그 뒤의 글은 색인에 넣지 않는다.
    (검색 후에 거르면 단어 가중치(IDF) 계산에는 섞이기 때문에 여기서 뺀다)
    """
    tokenize = TOKENIZERS[tokenizer_name]
    chunks = [c for c in get_all_chunks()
              if max_post_id is None or c["post_id"] <= max_post_id]
    tokens = [tokenize(c["chunk_text"]) for c in chunks]
    return {
        "tokenize": tokenize,
        "chunks": chunks,
        "token_sets": [set(t) for t in tokens],
        "bm25": BM25Okapi(tokens) if chunks else None,
    }


def bm25_search(index: dict, query: str, k: int) -> list[dict]:
    """[{"post_id","title","chunk_text","bm25","match_ratio"}] bm25 점수 높은 순.

    match_ratio: 질의 토큰(중복 제거) 중 그 조각에 실제로 있는 토큰의 비율.
    하나도 일치하지 않는 조각은 결과에서 뺀다. 같은 글은 점수가 가장 높은 조각 하나만 남긴다.
    """
    query_tokens = index["tokenize"](query)
    unique = set(query_tokens)
    if not unique or index["bm25"] is None:
        return []

    best = {}  # post_id -> 결과
    for chunk, tokens, score in zip(index["chunks"], index["token_sets"],
                                    index["bm25"].get_scores(query_tokens)):
        matched = len(unique & tokens)
        if matched == 0:
            continue
        post_id = chunk["post_id"]
        if post_id not in best or score > best[post_id]["bm25"]:
            best[post_id] = {
                "post_id": post_id,
                "title": chunk["title"],
                "chunk_text": chunk["chunk_text"],
                "bm25": float(score),
                "match_ratio": matched / len(unique),
            }
    return sorted(best.values(), key=lambda r: r["bm25"], reverse=True)[:k]
