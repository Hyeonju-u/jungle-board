"""RAG: 질문과 비슷한 게시글을 찾아, 그 글을 근거로 LLM이 답하게 한다."""
import numpy as np
from llm import generate, embed
from db import get_all_chunks

MIN_SCORE = 0.45   # 근거 부족 기준값. 테스트 후 조정 예정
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
    raise NotImplementedError


def build_prompt(question: str, results: list[dict]) -> str:
    """LLM에게 보낼 프롬프트를 만든다."""
    # TODO (내가 작성): 규칙 + [참고 게시글] + [질문]
    raise NotImplementedError


def ask(question: str) -> dict:
    """반환: {"answer": str, "sources": [{"post_id", "title", "score"}], "enough": bool}
    - 1등 점수가 MIN_SCORE 미만이면 LLM을 호출하지 않고 enough=False로 근거 부족 답변
    """
    # TODO (내가 작성)
    raise NotImplementedError
