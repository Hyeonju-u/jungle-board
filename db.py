"""DB 연결과 테이블 생성을 담당하는 파일."""
import os
import sqlite3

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
    """)
