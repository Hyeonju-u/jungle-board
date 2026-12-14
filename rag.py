"""RAG: 질문과 비슷한 게시글을 찾아, 그 글을 근거로 LLM이 답하게 한다."""
import numpy as np
import time 
from llm import generate, embed
from db import get_all_chunks

MIN_SCORE = 0.5   # 근거 부족 기준값. 테스트 후 조정 예정
TOP_K = 3


def cosine(a, b):
    a = np.array(a)
    b = np.array(b)
    return np.dot(a, b) / (np.linalg.norm(a) * np.linalg.norm(b))


def search(question: str, k: int = TOP_K) -> list[dict]:
    """질문과 가장 비슷한 게시글 k개.
    반환: [{"post_id", "title", "chunk_text", "score"}, ...]  점수 높은 순
    - 같은 글의 조각이 여러 개 걸리면 점수 가장 높은 하나만 남긴다
    """
    # TODO (내가 작성): get_all_chunks()로 조각을 가져와 test_llm.py의 search 로직 적용
    chunks = get_all_chunks()
    s = embed([question])[0]
    scores =[]
    for i in range(len(chunks)): 
            sc = cosine(s,chunks[i]["embedding"])
            scores.append({
            "post_id":chunks[i]["post_id"],
            "title":chunks[i]["title"],
            "chunk_text":chunks[i]["chunk_text"],
            "score": sc,
            
            })
    scores.sort(key =lambda x:x["score"],reverse=True)
    return scores[:k]
    raise NotImplementedError


def build_prompt(question: str, results: list[dict]) -> str:
    """LLM에게 보낼 프롬프트를 만든다."""
    rules = (
    "너는 크래프톤 정글 익명 커뮤니티의 도우미야.\n"
    "이 커뮤니티에서 '번개'는 즉석 소모임 모집 글을 뜻해.\n"
    "아래 [참고 게시글]은 질문과 관련 있다고 검색된 글들이야.\n"
    "이 글들 중 질문에 도움이 되는 내용을 골라 한국어로 답해. 관련 글이 있으면 제목과 함께 소개해.\n"
    "게시글에 없는 사실은 덧붙이지 마.\n"
    "답변 끝에 근거로 쓴 게시글 번호를 적어. 반드시 [참고 게시글]에 있는 [글 번호] 중에서만 골라.\n"
    "답변은 3~4문장으로 짧게 해.\n"
)

    context = ""
    for r in results:
        context += f"[글 {r['post_id']}]\n"
        context += f"{r['chunk_text']}\n\n"

    return rules + "\n[참고 게시글]\n" + context + "[질문]\n" + question


    raise NotImplementedError


def ask(question: str) -> dict:
    """반환: {"answer": str, "sources": [{"post_id", "title", "score"}], "enough": bool}"""
    t0 = time.perf_counter()                         # ← 추가: 시작 시각

    results = search(question)

    t1 = time.perf_counter()                         # ← 추가: 검색 끝난 시각

    sources = []
    for r in results:
        sources.append({
            "post_id": r["post_id"],
            "title": r["title"],
            "score": round(float(r["score"]), 3),
        })

    if not results or results[0]["score"] < MIN_SCORE:
        print(f"[시간] 검색 {t1 - t0:.2f}초 / 생성 안 함 (근거 부족)")   # ← 추가
        return {
            "answer": "관련 게시글이 부족해서 근거 있는 답변을 드리기 어려워요. 질문을 조금 더 구체적으로 써 주세요.",
            "sources": sources,
            "enough": False,
        }

    good = []
    for r in results:
        if r["score"] >= MIN_SCORE:
            good.append(r)

    prompt = build_prompt(question, good)
    answer = generate(prompt)

    t2 = time.perf_counter()                         # ← 추가: 생성 끝난 시각
    print(f"[시간] 검색 {t1 - t0:.2f}초 / 생성 {t2 - t1:.2f}초")   # ← 추가

    used = []
    for s in sources:
        if s["score"] >= MIN_SCORE:
            used.append(s)

    return {"answer": answer, "sources": used, "enough": True}

    # ⑤ 프롬프트 만들고 LLM 호출
    prompt = build_prompt(question, over_avg)
    answer = generate(prompt)

    used = []
    for s in sources:
        if s["score"] >= MIN_SCORE:
            used.append(s)

    return {"answer": answer, "sources": used, "enough": True}