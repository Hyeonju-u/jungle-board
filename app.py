"""Flask 앱: API 라우트와 static 폴더의 화면 파일을 제공한다."""
import json
from datetime import datetime

from flask import Flask, jsonify, request

import rag
from agent import run_agent
from db import CATEGORIES, LABS, create_tables, get_connection
from rag_index import index_post

# static_url_path="" 이면 static/post.html 을 /post.html 주소로 열 수 있다
app = Flask(__name__, static_folder="static", static_url_path="")
app.json.ensure_ascii = False  # JSON 응답에서 한글을 그대로 보여준다

SQLITE_MAX_INT = 2**63 - 1  # SQLite가 저장할 수 있는 가장 큰 정수


# ---------- 공통 함수 ----------

def error(message, status):
    """오류 응답 형식을 한 곳에서 만든다."""
    return jsonify({"error": message}), status


@app.errorhandler(404)
def not_found(_):
    return error("요청한 주소를 찾을 수 없습니다", 404)


@app.errorhandler(405)
def method_not_allowed(_):
    return error("허용되지 않는 요청 방식입니다", 405)


def now_text():
    return datetime.now().isoformat(timespec="seconds")  # 2026-12-11T14:22:00


def post_to_dict(row):
    post = dict(row)
    post["tags"] = json.loads(post["tags"])  # DB의 JSON 문자열 -> 파이썬 리스트
    return post


def find_visible_post(conn, post_id):
    """보이는 글 1개를 찾는다. 없으면 None."""
    if post_id > SQLITE_MAX_INT:
        return None
    return conn.execute(
        "SELECT * FROM posts WHERE id = ? AND status = 'visible'", (post_id,)
    ).fetchone()


def read_json_object():
    """요청 본문이 JSON 객체면 dict, 아니면 None."""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else None


def check_text(data, field, max_length):
    """문자열 필드 검증. (앞뒤 공백을 뺀 값, 오류 메시지)를 돌려준다."""
    value = data.get(field)
    if not isinstance(value, str):
        return None, f"{field}: 문자열로 입력해야 합니다"
    value = value.strip()
    if not 1 <= len(value) <= max_length:
        return None, f"{field}: 공백을 제외하고 1~{max_length}자여야 합니다"
    return value, None


def check_lab(data):
    if data.get("lab") not in LABS:
        return f"lab: {', '.join(LABS)} 중 하나를 선택해야 합니다"
    return None


def reindex(post_id):
    """저장한 글을 다시 색인한다. 실패해도 저장은 이미 끝났으므로 경고만 남긴다."""
    try:
        index_post(post_id)
    except Exception as e:  # Ollama가 꺼져 있어도 글쓰기는 되어야 한다
        app.logger.warning("글 %s 재색인 실패: %s", post_id, e)


# ---------- 화면 ----------

@app.get("/")
def index():
    return app.send_static_file("index.html")


# ---------- API ----------

@app.get("/api/options")
def get_options():
    """화면 드롭다운이 쓸 랩·카테고리 목록."""
    return jsonify({"labs": LABS, "categories": CATEGORIES})


@app.get("/api/posts")
def list_posts():
    # 1. 쿼리 문자열 검증
    try:
        page = int(request.args.get("page", "1"))
        size = int(request.args.get("size", "10"))
    except ValueError:
        return error("page와 size는 정수여야 합니다", 400)
    if page < 1 or size < 1:
        return error("page와 size는 1 이상이어야 합니다", 400)
    size = min(size, 50)
    offset = (page - 1) * size  # 앞 페이지의 글 수만큼 건너뛴다

    # category는 선택 사항. 없으면 전체 글을 보여준다
    where = "p.status = 'visible'"
    params = []
    category = request.args.get("category")
    if category:
        if category not in CATEGORIES:
            return error(f"category: {', '.join(CATEGORIES)} 중 하나여야 합니다", 400)
        where += " AND p.category = ?"  # 값은 ?로 넘긴다
        params.append(category)
    # lab도 선택 사항. 랩 카드를 누르면 그 랩 글만 보여준다
    lab = request.args.get("lab")
    if lab:
        if lab not in LABS:
            return error(f"lab: {', '.join(LABS)} 중 하나여야 합니다", 400)
        where += " AND p.lab = ?"
        params.append(lab)

    conn = get_connection()
    try:
        # 2. 조건에 맞는 글 개수 (페이지 수 계산용)
        total = conn.execute(
            f"SELECT COUNT(*) FROM posts p WHERE {where}", params
        ).fetchone()[0]

        # 3. 이번 페이지의 글. 댓글 수는 서브쿼리로 함께 센다
        rows = []
        if offset < total:
            rows = conn.execute(
                f"""
                SELECT p.id, p.title, p.author, p.lab, p.category, p.tags, p.created_at,
                       (SELECT COUNT(*) FROM comments c
                         WHERE c.post_id = p.id AND c.status = 'visible') AS comment_count
                  FROM posts p
                 WHERE {where}
                 ORDER BY p.created_at DESC, p.id DESC
                 LIMIT ? OFFSET ?
                """,
                (*params, size, offset),
            ).fetchall()
    finally:
        conn.close()

    return jsonify({
        "posts": [post_to_dict(row) for row in rows],
        "page": page,
        "size": size,
        "total": total,
        "total_pages": (total + size - 1) // size,  # 나눗셈 올림
    })


@app.get("/api/posts/<int:post_id>")
def get_post(post_id):
    conn = get_connection()
    try:
        # 쿼리 1: 글 조회. 없으면 댓글은 조회하지 않는다
        row = find_visible_post(conn, post_id)
        if row is None:
            return error("존재하지 않거나 숨김 처리된 글입니다", 404)

        # 쿼리 2: 댓글 조회 (오래된 순)
        comments = conn.execute(
            "SELECT * FROM comments WHERE post_id = ? AND status = 'visible' "
            "ORDER BY created_at ASC, id ASC",
            (post_id,),
        ).fetchall()
    finally:
        conn.close()

    post = post_to_dict(row)
    post["comments"] = [dict(comment) for comment in comments]
    return jsonify(post)


@app.post("/api/posts")
def create_post():
    data = read_json_object()
    if data is None:
        return error("요청 본문은 JSON 객체여야 합니다", 400)

    # 검증: 틀린 필드를 만나면 바로 400
    title, message = check_text(data, "title", 100)
    if message:
        return error(message, 400)
    body, message = check_text(data, "body", 5000)
    if message:
        return error(message, 400)
    message = check_lab(data)
    if message:
        return error(message, 400)
    if data.get("category") not in CATEGORIES:
        return error(f"category: {', '.join(CATEGORIES)} 중 하나를 선택해야 합니다", 400)

    tags = data.get("tags", [])
    if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
        return error("tags: 문자열 배열이어야 합니다", 400)
    if len(tags) > 5:
        return error("tags: 최대 5개까지 입력할 수 있습니다", 400)
    if any(len(tag) > 20 for tag in tags):
        return error("tags: 태그 하나는 20자 이하여야 합니다", 400)

    conn = get_connection()
    try:
        with conn:  # 성공하면 자동 commit
            # author와 status는 넣지 않으므로 DB 기본값('익명', 'visible')이 쓰인다
            cursor = conn.execute(
                "INSERT INTO posts (title, body, lab, category, tags, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (title, body, data["lab"], data["category"],
                 json.dumps(tags, ensure_ascii=False), now_text()),
            )
        row = find_visible_post(conn, cursor.lastrowid)
    finally:
        conn.close()

    reindex(row["id"])  # 새 글도 검색되도록 색인
    return jsonify(post_to_dict(row)), 201


@app.post("/api/posts/<int:post_id>/comments")
def create_comment(post_id):
    data = read_json_object()
    if data is None:
        return error("요청 본문은 JSON 객체여야 합니다", 400)
    body, message = check_text(data, "body", 1000)
    if message:
        return error(message, 400)
    message = check_lab(data)
    if message:
        return error(message, 400)

    conn = get_connection()
    try:
        if find_visible_post(conn, post_id) is None:
            return error("존재하지 않거나 숨김 처리된 글입니다", 404)
        with conn:
            cursor = conn.execute(
                "INSERT INTO comments (post_id, lab, body, created_at) VALUES (?, ?, ?, ?)",
                (post_id, data["lab"], body, now_text()),
            )
        row = conn.execute(
            "SELECT * FROM comments WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
    finally:
        conn.close()

    reindex(post_id)  # 댓글도 문서에 들어가므로 글을 다시 색인
    return jsonify(dict(row)), 201


@app.post("/api/rag/ask")
def rag_ask():
    data = read_json_object()
    if data is None:
        return error("요청 본문은 JSON 객체여야 합니다", 400)
    question = data.get("question")
    if not isinstance(question, str) or not 2 <= len(question.strip()) <= 300:
        return error("question: 공백을 제외하고 2~300자여야 합니다", 400)

    try:
        return jsonify(rag.ask(question.strip()))
    except NotImplementedError:
        return error("RAG 검색이 아직 구현되지 않았습니다", 501)
    except Exception:
        # 원인은 콘솔에 남긴다. rag.py를 작성하다 난 버그도 여기로 온다
        app.logger.exception("RAG 질문 처리 실패")
        return error("AI 서버에 연결할 수 없습니다. Ollama 실행 여부를 확인하세요", 503)


@app.post("/api/agent/run")
def agent_run():
    data = read_json_object()
    if data is None:
        return error("요청 본문은 JSON 객체여야 합니다", 400)
    mode = data.get("mode", "auto")
    if mode not in ("auto", "check"):
        return error("mode: auto, check 중 하나여야 합니다", 400)

    # 문자열이 아닌 값은 빈 문자열로 본다
    texts = {}
    for field in ("request", "title", "body"):
        value = data.get(field)
        texts[field] = value.strip() if isinstance(value, str) else ""

    if mode == "check" and not (texts["title"] and texts["body"]):
        return error("title, body: 점검하려면 제목과 본문을 모두 입력해야 합니다", 400)
    if mode == "auto" and not 2 <= len(texts["request"]) <= 500:
        return error("request: 공백을 제외하고 2~500자여야 합니다", 400)

    category = data.get("category")  # 안 보내거나 빈 값이면 Q&A 규칙
    if category not in CATEGORIES:
        category = None

    return jsonify(run_agent(post_id=data.get("post_id"), mode=mode, category=category, **texts))


# seed.py를 실행하지 않았어도 테이블은 있도록 시작할 때 만든다
_conn = get_connection()
create_tables(_conn)
_conn.close()

if __name__ == "__main__":
    # macOS는 5000번 포트를 AirPlay가 쓰는 경우가 많아 5001번을 사용한다
    app.run(port=5001, debug=True)
