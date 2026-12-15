"""DB 연결과 테이블 생성을 담당하는 파일."""
import json
import os
import sqlite3
from datetime import datetime

# 랩·카테고리 목록은 여기 한 곳에서만 정의한다.
# 테이블 CHECK 제약, API 검증, 화면 드롭다운이 모두 이 값을 쓴다.
LABS = ["게임랩", "게임테크랩", "SW-AI랩"]
CATEGORIES = ["자유", "Q&A", "번개", "중고거래"]

# 어느 폴더에서 실행해도 같은 DB 파일을 쓰도록, 이 파일 기준 경로를 만든다.
DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "board.db")


def get_connection():
    """DB 연결을 새로 만든다. 다 쓴 뒤에는 close() 해야 한다."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row  # row["title"]처럼 컬럼 이름으로 꺼낼 수 있다
    conn.execute("PRAGMA foreign_keys = ON")  # SQLite는 연결할 때마다 켜야 한다
    return conn


def _sql_list(values):
    """['a', 'b'] -> "'a', 'b'" (위 상수로 CHECK 제약을 만들 때만 사용)"""
    return ", ".join(f"'{value}'" for value in values)


def create_tables(conn):
    conn.executescript(f"""
        CREATE TABLE IF NOT EXISTS posts (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            title      TEXT NOT NULL,
            body       TEXT NOT NULL,
            author     TEXT NOT NULL DEFAULT '익명',
            lab        TEXT NOT NULL CHECK (lab IN ({_sql_list(LABS)})),
            category   TEXT NOT NULL CHECK (category IN ({_sql_list(CATEGORIES)})),
            tags       TEXT NOT NULL DEFAULT '[]',          -- JSON 배열 문자열
            status     TEXT NOT NULL DEFAULT 'visible'
                       CHECK (status IN ('visible', 'review', 'blocked')),
            created_at TEXT NOT NULL                         -- 예: 2026-12-11T14:22:00
        );

        CREATE TABLE IF NOT EXISTS comments (
            id         INTEGER PRIMARY KEY AUTOINCREMENT,
            post_id    INTEGER NOT NULL REFERENCES posts(id),
            author     TEXT NOT NULL DEFAULT '익명',
            lab        TEXT NOT NULL CHECK (lab IN ({_sql_list(LABS)})),
            body       TEXT NOT NULL,
            status     TEXT NOT NULL DEFAULT 'visible'
                       CHECK (status IN ('visible', 'review', 'blocked')),
            created_at TEXT NOT NULL
        );

        -- RAG 검색용: 글을 조각으로 나누고 조각마다 임베딩을 저장한다
        CREATE TABLE IF NOT EXISTS chunks (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            post_id     INTEGER NOT NULL REFERENCES posts(id),
            chunk_index INTEGER NOT NULL,        -- 이 글의 몇 번째 조각인지 (0부터)
            chunk_text  TEXT NOT NULL,           -- 임베딩한 원문 조각
            embedding   TEXT NOT NULL,           -- 1024개 실수의 JSON 배열 문자열
            created_at  TEXT NOT NULL
        );

        -- AI가 부른 tool 기록 (무슨 입력으로 불렀고, 성공했는지)
        CREATE TABLE IF NOT EXISTS tool_logs (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            tool_name   TEXT NOT NULL,
            input_json  TEXT NOT NULL,          -- 받은 입력 그대로 (JSON 문자열)
            ok          INTEGER NOT NULL,       -- 1 성공, 0 실패
            error_code  TEXT,                   -- 실패 시 오류 코드
            error       TEXT,                   -- 실패 시 오류 메시지
            duration_ms INTEGER NOT NULL,
            created_at  TEXT NOT NULL
        );

        -- Agent 실행 1번 = 1줄. 어떤 순서로 무엇을 했는지 남긴다
        CREATE TABLE IF NOT EXISTS agent_runs (
            id             INTEGER PRIMARY KEY AUTOINCREMENT,
            request        TEXT NOT NULL,          -- 사용자 요청 원문 (점검이면 제목+본문 앞부분)
            request_type   TEXT NOT NULL,          -- DUPLICATE_CHECK | WRITING_HELP | THREAD_SUMMARY | QUESTION
            tools_used     TEXT NOT NULL,          -- JSON 배열, 호출 순서대로 (중복 포함)
            steps          TEXT NOT NULL,          -- JSON 배열
            final          TEXT NOT NULL,          -- 최종 결과 JSON
            ok             INTEGER NOT NULL,
            stopped_reason TEXT NOT NULL,          -- done | final | max_steps | parse_error | error
            tool_calls     INTEGER NOT NULL,       -- tool 호출 횟수
            llm_calls      INTEGER NOT NULL,       -- LLM 호출 횟수 (비용 지표)
            duration_ms    INTEGER NOT NULL,
            created_at     TEXT NOT NULL
        );
    """)


def get_all_chunks() -> list[dict]:
    """검색에 쓸 모든 조각. 보이는(visible) 글의 조각만 돌려준다."""
    conn = get_connection()
    try:
        # 조각에는 제목이 없으므로 posts와 JOIN해서 글 정보를 함께 가져온다.
        # 색인한 뒤에 숨김 처리된 글도 여기서 걸러진다.
        rows = conn.execute("""
            SELECT c.post_id, p.title, p.category, p.lab,
                   c.chunk_index, c.chunk_text, c.embedding
              FROM chunks c
              JOIN posts p ON p.id = c.post_id
             WHERE p.status = 'visible'
             ORDER BY c.post_id, c.chunk_index
        """).fetchall()
    finally:
        conn.close()

    chunks = []
    for row in rows:
        chunk = dict(row)
        chunk["embedding"] = json.loads(chunk["embedding"])  # 문자열 -> list[float]
        chunks.append(chunk)
    return chunks


def save_tool_log(tool_name, args, ok, error_code, error, duration_ms):
    """tool 호출 1건을 기록한다. 실패한 호출도 남긴다."""
    conn = get_connection()
    try:
        with conn:
            conn.execute(
                "INSERT INTO tool_logs "
                "(tool_name, input_json, ok, error_code, error, duration_ms, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (tool_name, json.dumps(args, ensure_ascii=False), int(ok), error_code, error,
                 int(duration_ms), datetime.now().isoformat(timespec="seconds")),
            )
    finally:
        conn.close()


def get_recent_tool_logs(limit=20) -> list[dict]:
    """최근 tool 기록. 새 것부터."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM tool_logs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    finally:
        conn.close()
    return [dict(row) for row in rows]


def save_agent_run(request, request_type, tools_used, steps, final, ok,
                   stopped_reason, tool_calls, llm_calls, duration_ms):
    """Agent 실행 1건을 저장한다. 리스트와 dict는 JSON 문자열로 바꿔 넣는다."""
    def to_json(value):
        return json.dumps(value, ensure_ascii=False)

    conn = get_connection()
    try:
        with conn:
            conn.execute(
                "INSERT INTO agent_runs (request, request_type, tools_used, steps, final, ok, "
                "stopped_reason, tool_calls, llm_calls, duration_ms, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (request, request_type, to_json(tools_used), to_json(steps), to_json(final),
                 int(ok), stopped_reason, tool_calls, llm_calls, int(duration_ms),
                 datetime.now().isoformat(timespec="seconds")),
            )
    finally:
        conn.close()


def get_recent_agent_runs(limit=10) -> list[dict]:
    """최근 Agent 실행 기록. 새 것부터."""
    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT * FROM agent_runs ORDER BY id DESC LIMIT ?", (limit,)
        ).fetchall()
    finally:
        conn.close()

    runs = []
    for row in rows:
        run = dict(row)
        for key in ("tools_used", "steps", "final"):
            run[key] = json.loads(run[key])
        runs.append(run)
    return runs
