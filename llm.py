# Day 2: generate(), embed() 구현 예정
import os
import requests
from dotenv import load_dotenv

load_dotenv()  # .env 파일을 읽어서 환경변수로 등록
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
GEN_MODEL = os.getenv("GEN_MODEL", "qwen3:8b")
EMBED_MODEL = os.getenv("EMBED_MODEL", "bge-m3")


def generate(prompt: str, think: bool = False) -> str:
    """글 → 글. LLM에게 프롬프트를 보내고 답변 글만 돌려준다."""
    body = {
    "model": GEN_MODEL,
    "prompt": prompt,
    "stream": False,
    "think": think,
    "keep_alive": "30m",     # ← 추가
}
    res = requests.post(f"{OLLAMA_URL}/api/generate", json=body, timeout=120)
    res.raise_for_status()   # 4xx, 5xx 응답이면 여기서 에러를 냄
    data = res.json()
    return data["response"]


def embed(texts: list[str]) -> list[list[float]]:
    """글 여러 개 → 벡터 여러 개. 순서는 입력 순서와 같다."""
    body = { "model":EMBED_MODEL,
             "input":texts,
    }
    res = requests.post(f"{OLLAMA_URL}/api/embed", json=body, timeout=120)
    res.raise_for_status()
    data = res.json()
    return data["embeddings"]