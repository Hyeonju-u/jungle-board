"""board.db를 새로 만들고 seed.json의 글과 댓글을 넣는 스크립트."""
import json
import os

from db import CATEGORIES, DB_PATH, create_tables, get_connection

SEED_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "seed.json")


def main():
    # 1. 기존 DB 삭제 (처음 실행이면 파일이 없다)
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)

    with open(SEED_PATH, encoding="utf-8") as f:
        posts = json.load(f)

    conn = get_connection()
    try:
        # 2. 테이블 생성
        create_tables(conn)

        # 3. 삽입. with conn: 블록은 성공하면 commit, 오류가 나면 rollback 한다
        with conn:
            for post in posts:
                # 값은 문자열을 이어 붙이지 않고 ?로 넘긴다 (SQL 인젝션 방지)
                cursor = conn.execute(
                    "INSERT INTO posts (title, body, lab, category, tags, status, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (
                        post["title"],
                        post["body"],
                        post["lab"],
                        post["category"],
                        json.dumps(post["tags"], ensure_ascii=False),
                        post["status"],
                        post["created_at"],
                    ),
                )
                for comment in post["comments"]:
                    conn.execute(
                        "INSERT INTO comments (post_id, lab, body, created_at) VALUES (?, ?, ?, ?)",
                        (cursor.lastrowid, comment["lab"], comment["body"], comment["created_at"]),
                    )

        # 4. 삽입 결과 출력
        post_count = conn.execute("SELECT COUNT(*) FROM posts").fetchone()[0]
        comment_count = conn.execute("SELECT COUNT(*) FROM comments").fetchone()[0]
        print(f"글 {post_count}개, 댓글 {comment_count}개 삽입 완료")

        for category in CATEGORIES:
            count = conn.execute(
                "SELECT COUNT(*) FROM posts WHERE category = ?", (category,)
            ).fetchone()[0]
            print(f"- {category}: {count}개")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
