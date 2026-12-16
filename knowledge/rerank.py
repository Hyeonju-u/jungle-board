"""cross-encoder 리랭커 (평가 전용. 앱에서는 쓰지 않는다).

bi-encoder(bge-m3)는 질문과 글을 따로 임베딩해 비교하지만,
cross-encoder는 (질문, 글) 쌍을 함께 읽고 관련성 점수를 낸다.
"""
import torch
from sentence_transformers import CrossEncoder

MODEL_NAME = "BAAI/bge-reranker-v2-m3"
_model = None


def load_model() -> CrossEncoder:
    """모델을 한 번만 로드한다. 맥 GPU(MPS)를 쓸 수 없으면 CPU."""
    global _model
    if _model is None:
        device = "mps" if torch.backends.mps.is_available() else "cpu"
        _model = CrossEncoder(MODEL_NAME, device=device)
    return _model


def rerank(question: str, candidates: list[dict]) -> list[dict]:
    """각 후보에 rerank_score(0~1)를 붙여 높은 순으로 돌려준다. 입력 목록은 바꾸지 않는다."""
    if not candidates:
        return []
    # sigmoid를 명시한다. sentence-transformers 6.3.0에서 num_labels=1의 기본값과 같다
    scores = load_model().predict(
        [(question, c["chunk_text"]) for c in candidates],
        activation_fn=torch.nn.Sigmoid(), show_progress_bar=False)
    ranked = [{**c, "rerank_score": float(s)} for c, s in zip(candidates, scores)]
    return sorted(ranked, key=lambda c: c["rerank_score"], reverse=True)
