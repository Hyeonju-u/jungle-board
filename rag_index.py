"""게시글을 조각으로 나눠 임베딩하고 chunks 테이블에 저장한다(색인).

실행: python rag_index.py
"""
import json
import sys
import time
from datetime import datetime

import requests

from db import create_tables, get_connection
from llm import embed

# 게시글은 대부분 짧아서 조각 1개가 된다
CHUNK_SIZE = 500     # 조각 하나의 최대 글자 수
CHUNK_OVERLAP = 100  # 이웃한 조각끼리 겹치는 글자 수


def post_to_document(post: dict, comments: list[dict]) -> str:
    """글과 댓글을 임베딩할 문서 하나로 합친다."""
    lines = [
        f"제목: {post['title']}",
        f"분류: {post['category']} | 랩: {post['lab']}",
        f"태그: {', '.join(post['tags'])}",
        f"본문: {post['body']}",
    ]
    # 숨김 처리된 댓글은 검색에 들어가면 안 된다
    visible = [c for c in comments if c["status"] == "visible"]
    if visible:
        lines.append("댓글:")
        for comment in visible:
            lines.append(f"- ({comment['lab']}) {comment['body']}")
    return "\n".join(lines)


def chunk_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> list[str]:
    """글자 수 기준으로 자른다. 다음 조각은 이전 조각 끝의 overlap글자부터 시작한다."""
    chunks = []
    start = 0
    while True:
        chunks.append(text[start:start + size])
        if start + size >= len(text):  # 끝까지 담았으면 멈춘다
            return chunks
        start += size - overlap        # 겹치는 만큼 덜 전진한다


def index_post(post_id: int) -> int:
    """글 하나를 다시 색인한다. 만든 조각 수를 돌려준다."""
    conn = get_connection()
    try:
        post = conn.execute(
            "SELECT * FROM posts WHERE id = ? AND status = 'visible'", (post_id,)
        ).fetchone()

        chunks, vectors = [], []
        if post is not None:
            comments = conn.execute(
                "SELECT * FROM comments WHERE post_id = ? ORDER BY created_at, id",
                (post_id,),
            ).fetchall()
            post = dict(post)
            post["tags"] = json.loads(post["tags"])
            chunks = chunk_text(post_to_document(post, [dict(c) for c in comments]))
            vectors = embed(chunks)  # 조각 전체를 한 번에 보낸다

        # 삭제와 삽입을 한 트랜잭션으로 묶는다.
        # 임베딩을 먼저 끝냈으므로, embed()가 실패하면 기존 조각은 그대로 남는다.
        now = datetime.now().isoformat(timespec="seconds")
        with conn:
            conn.execute("DELETE FROM chunks WHERE post_id = ?", (post_id,))
            for i, (text, vector) in enumerate(zip(chunks, vectors)):
                conn.execute(
                    "INSERT INTO chunks (post_id, chunk_index, chunk_text, embedding, created_at) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (post_id, i, text, json.dumps(vector), now),
                )
    finally:
        conn.close()
    return len(chunks)


def build_index() -> None:
    """chunks를 비우고 보이는 모든 글을 색인한다."""
    started = time.time()

    conn = get_connection()
    try:
        create_tables(conn)  # 예전에 만든 DB에는 chunks 테이블이 없을 수 있다
        with conn:
            conn.execute("DELETE FROM chunks")
        post_ids = [
            row["id"]
            for row in conn.execute("SELECT id FROM posts WHERE status = 'visible' ORDER BY id")
        ]
    finally:
        conn.close()

    total_chunks = 0
    for number, post_id in enumerate(post_ids, start=1):
        count = index_post(post_id)
        total_chunks += count
        print(f"[{number}/{len(post_ids)}] 글 {post_id} → 조각 {count}개")

    print(f"완료: 글 {len(post_ids)}개, 조각 {total_chunks}개, 걸린 시간 {time.time() - started:.1f}초")


if __name__ == "__main__":
    try:
        build_index()
    except requests.RequestException as e:
        # 긴 스택 트레이스 대신 원인만 짧게 알려준다
        print("Ollama가 실행 중인지 확인하세요")
        print(f"(원인: {type(e).__name__})")
        sys.exit(1)
