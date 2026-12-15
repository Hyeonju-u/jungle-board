"""AI가 호출할 수 있는 tool들. 전부 읽기 전용이다(SELECT만 쓴다).

AI는 이 코드를 보지 못하고 이름·설명·입력 스키마(TOOLS)만 읽고 tool을 고른다.
"""
import copy
import json
from datetime import datetime, timedelta

import requests

import rag
from db import CATEGORIES, LABS, get_connection, save_tool_log  # save_tool_log는 call_tool()에서 쓴다
from llm import generate

SNIPPET_LENGTH = 80       # 목록에 보여줄 본문 앞부분
MAX_BODY_LENGTH = 1500
MAX_COMMENTS = 10
MAX_COMMENT_LENGTH = 300
MAX_TAG_LENGTH = 20
SQLITE_MAX_INT = 2**63 - 1

LLM_UNAVAILABLE_MESSAGE = "AI 서버에 연결할 수 없습니다. Ollama 실행 여부를 확인하세요"


class ToolError(Exception):
    """tool 실행 중 '예상된 실패'. code와 사용자/LLM용 message를 가진다."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


# ---------- tool 1: search_posts ----------

def search_posts(query=None, category=None, lab=None, days=None, limit=5) -> dict:
    # query가 있으면 먼저 뜻이 비슷한 글 후보를 고른다
    scores = {}  # post_id -> 점수. 넣은 순서(점수 높은 순)가 유지된다
    if query is not None:
        try:
            results = rag.search(query, k=20)
        except requests.RequestException:
            raise ToolError("LLM_UNAVAILABLE", LLM_UNAVAILABLE_MESSAGE
                            + ". query를 빼면 category, lab, days 조건 검색은 할 수 있습니다")
        for result in results:
            # 같은 글의 조각이 여러 개면 처음(가장 높은 점수) 것만 남긴다
            scores.setdefault(result["post_id"], round(float(result["score"]), 3))
        if not scores:
            return {"count": 0, "posts": []}

    # 조건을 SQL로 만든다. 값은 문자열에 끼워 넣지 않고 ?로 넘긴다
    where = ["status = 'visible'"]
    params = []
    if category is not None:
        where.append("category = ?")
        params.append(category)
    if lab is not None:
        where.append("lab = ?")
        params.append(lab)
    if days is not None:
        # "2026-12-01T00:00:00" 형식은 문자열 비교가 곧 시간 비교다
        cutoff = datetime.now() - timedelta(days=days)
        where.append("created_at >= ?")
        params.append(cutoff.isoformat(timespec="seconds"))
    if query is not None:
        where.append(f"id IN ({', '.join('?' for _ in scores)})")
        params.extend(scores)

    conn = get_connection()
    try:
        rows = conn.execute(
            "SELECT id, title, body, category, lab, created_at FROM posts "
            f"WHERE {' AND '.join(where)} ORDER BY created_at DESC, id DESC",
            params,
        ).fetchall()
    finally:
        conn.close()

    if query is not None:  # 최신순이 아니라 점수 순으로 다시 정렬
        rows.sort(key=lambda row: scores[row["id"]], reverse=True)

    posts = []
    for row in rows[:limit]:
        snippet = row["body"][:SNIPPET_LENGTH]
        if len(row["body"]) > SNIPPET_LENGTH:
            snippet += "..."
        posts.append({
            "post_id": row["id"],
            "title": row["title"],
            "category": row["category"],
            "lab": row["lab"],
            "created_at": row["created_at"],
            "score": scores.get(row["id"]),  # query가 없으면 None(null)
            "snippet": snippet,
        })
    return {"count": len(posts), "posts": posts}


# ---------- tool 2: get_post ----------

def get_post(post_id: int) -> dict:
    not_found = ToolError(
        "NOT_FOUND",
        f"post_id {post_id}인 글이 없거나 숨김 처리되었습니다. search_posts로 post_id를 확인하세요",
    )
    if post_id > SQLITE_MAX_INT:
        raise not_found

    conn = get_connection()
    try:
        post = conn.execute(
            "SELECT * FROM posts WHERE id = ? AND status = 'visible'", (post_id,)
        ).fetchone()
        if post is None:
            raise not_found
        comments = conn.execute(
            "SELECT lab, body, created_at FROM comments "
            "WHERE post_id = ? AND status = 'visible' ORDER BY created_at, id",
            (post_id,),
        ).fetchall()
    finally:
        conn.close()

    # 긴 글은 잘라서 AI가 읽는 토큰을 아낀다
    truncated = (
        len(post["body"]) > MAX_BODY_LENGTH
        or len(comments) > MAX_COMMENTS
        or any(len(c["body"]) > MAX_COMMENT_LENGTH for c in comments[:MAX_COMMENTS])
    )
    result = {
        "post_id": post["id"],
        "title": post["title"],
        "category": post["category"],
        "lab": post["lab"],
        "tags": json.loads(post["tags"]),
        "created_at": post["created_at"],
        "body": post["body"][:MAX_BODY_LENGTH],
        "comments": [
            {"lab": c["lab"], "body": c["body"][:MAX_COMMENT_LENGTH], "created_at": c["created_at"]}
            for c in comments[:MAX_COMMENTS]
        ],
    }
    if truncated:
        result["truncated"] = True
    return result


# ---------- tool 3: suggest_tags ----------

def suggest_tags(title: str, body: str) -> dict:
    prompt = (
        "아래 게시글에 어울리는 태그를 추천해.\n"
        "한국어 태그 3개를 JSON 배열로만 답해. `#` 기호를 붙이지 마. 다른 말은 하지 마.\n\n"
        f"제목: {title}\n"
        f"본문: {body}"
    )
    try:
        answer = generate(prompt)
    except requests.RequestException:
        raise ToolError("LLM_UNAVAILABLE", LLM_UNAVAILABLE_MESSAGE)

    tags = _parse_tags(answer)
    if not tags:
        raise ToolError("LLM_BAD_OUTPUT", "태그 추천 결과를 해석하지 못했습니다. 다시 시도하세요")
    return {"tags": tags}


def _parse_tags(answer: str) -> list[str]:
    """LLM 답에서 [ ... ] 부분만 읽는다. 해석할 수 없으면 빈 리스트."""
    start = answer.find("[")
    end = answer.rfind("]")
    if start == -1 or end < start:
        return []
    try:
        items = json.loads(answer[start:end + 1])
    except json.JSONDecodeError:
        return []

    tags = []
    for item in items:
        if not isinstance(item, str):
            continue
        tag = item.strip().lstrip("#").strip()
        if 1 <= len(tag) <= MAX_TAG_LENGTH:  # 20자가 넘는 태그는 버린다
            tags.append(tag)
    return tags[:3]


# ---------- tool 명세 (AI에게 보여주는 메뉴판) ----------

TOOLS = {
    "search_posts": {
        "description": (
            "게시글을 검색해 목록을 돌려준다. `query`를 주면 뜻이 비슷한 글을 찾고(의미 검색), "
            "주지 않으면 최신 글을 조건으로 거른다. 결과에는 본문이 없으므로 글 내용이나 댓글이 "
            "필요하면 이어서 `get_post`를 호출하라. 글을 작성하거나 수정하는 용도로는 쓰지 마라."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 2, "maxLength": 200,
                          "description": "찾고 싶은 내용을 자연스러운 문장으로. 짧은 키워드보다 문장이 정확하다"},
                "category": {"type": "string", "enum": CATEGORIES},
                "lab": {"type": "string", "enum": LABS},
                "days": {"type": "integer", "minimum": 1, "maximum": 365,
                         "description": "최근 며칠 이내의 글만"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 10, "default": 5},
            },
            "required": [],
            "additionalProperties": False,
        },
        "func": search_posts,
    },
    "get_post": {
        "description": (
            "게시글 하나의 본문과 댓글을 가져온다. `search_posts`로 찾은 `post_id`의 자세한 "
            "내용이 필요할 때 쓴다. 목록 검색에는 쓰지 마라."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"post_id": {"type": "integer", "minimum": 1}},
            "required": ["post_id"],
            "additionalProperties": False,
        },
        "func": get_post,
    },
    "suggest_tags": {
        "description": (
            "제목과 본문을 보고 어울리는 태그 3개를 추천한다. 추천만 하고 저장하지 않는다. "
            "검색이나 중복 확인에는 쓰지 마라."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "minLength": 1, "maxLength": 100},
                "body": {"type": "string", "minLength": 1, "maxLength": 5000},
            },
            "required": ["title", "body"],
            "additionalProperties": False,
        },
        "func": suggest_tags,
    },
}


def list_tools() -> list[dict]:
    """AI에게 보여줄 메뉴판. func는 빼고 name, description, input_schema만."""
    return [
        {
            "name": name,
            "description": tool["description"],
            "input_schema": copy.deepcopy(tool["input_schema"]),
        }
        for name, tool in TOOLS.items()
    ]


# ---------- 입력 검증 ----------

def validate_args(schema: dict, args) -> str | None:
    """스키마대로 검사한다. 문제가 없으면 None, 있으면 '고치는 방법'이 담긴 한국어 메시지 1개."""
    if not isinstance(args, dict):
        return f"입력은 JSON 객체여야 합니다. 예: {_example(schema)}"

    properties = schema["properties"]
    for key in schema.get("required", []):
        if key not in args:
            return f"{key}는 필수입니다. 예: {_example(schema)}"

    if schema.get("additionalProperties") is False:
        for key in args:
            if key not in properties:
                return (f"알 수 없는 입력 '{key}'가 있습니다. "
                        f"사용할 수 있는 입력: {', '.join(properties)}")

    for key, value in args.items():
        if key in properties:
            message = _check_value(key, properties[key], value)
            if message:
                return message
    return None


def _check_value(key, rule, value):
    """값 하나를 검사한다."""
    if "enum" in rule and value not in rule["enum"]:
        return f"{key}는 {', '.join(rule['enum'])} 중 하나여야 합니다. 받은 값: {_show(value)}"

    if rule["type"] == "string":
        if not isinstance(value, str):
            return f"{key}는 문자열이어야 합니다. 받은 값: {_show(value)}"
        low, high = rule.get("minLength", 0), rule.get("maxLength")
        if len(value) < low or (high is not None and len(value) > high):
            return f"{key}는 {low}자 이상 {high}자 이하여야 합니다. 받은 길이: {len(value)}자"

    if rule["type"] == "integer":
        low, high = rule.get("minimum"), rule.get("maximum")
        # 파이썬에서 True는 int의 한 종류라서 bool을 따로 막아야 한다
        if (not isinstance(value, int) or isinstance(value, bool)
                or (low is not None and value < low) or (high is not None and value > high)):
            limits = []
            if low is not None:
                limits.append(f"{low} 이상")
            if high is not None:
                limits.append(f"{high} 이하의")
            elif limits:
                limits[-1] += "의"
            return f"{key}는 {' '.join(limits)} 정수여야 합니다. 받은 값: {_show(value)}"
    return None


def _show(value):
    """오류 메시지에 넣을 '받은 값'. 너무 길면 자른다."""
    text = repr(value)
    return text if len(text) <= 50 else text[:50] + "..."


def _example(schema):
    """필수 입력을 채운 예시 JSON."""
    samples = {"integer": 3, "string": "내용"}
    example = {
        key: samples[schema["properties"][key]["type"]] for key in schema.get("required", [])
    }
    return json.dumps(example, ensure_ascii=False)


def apply_defaults(schema: dict, args: dict) -> dict:
    """빠진 입력 중 default가 있는 것을 채운 새 dict를 돌려준다."""
    filled = dict(args)
    for key, rule in schema["properties"].items():
        if "default" in rule and key not in filled:
            filled[key] = rule["default"]
    return filled


# ---------- tool 호출 ----------

ERROR_CODES = ["UNKNOWN_TOOL", "INVALID_ARGUMENT", "NOT_FOUND", "LLM_UNAVAILABLE", "LLM_BAD_OUTPUT", "INTERNAL"]

import time
def call_tool(name: str, args: dict) -> dict:
    """AI의 tool 호출 요청을 받아 실행하고 결과를 돌려준다. 절대 예외를 밖으로 던지지 않는다.
    성공: {"ok": True,  "tool": name, "result": {...}}
    실패: {"ok": False, "tool": name, "error": {"code": "...", "message": "..."}}

    흐름:
      ① name이 TOOLS에 없으면 → UNKNOWN_TOOL (메시지에 사용 가능한 tool 이름 목록 포함)
      ② validate_args 실패 → INVALID_ARGUMENT (validate_args가 준 메시지 그대로)
      ③ apply_defaults 후 func(**args) 실행
         - ToolError → 그 code와 message
         - 그 외 예외 → INTERNAL ("tool 실행 중 예상하지 못한 오류가 발생했습니다")
      ④ 성공·실패 모두 save_tool_log로 기록 (걸린 시간 ms 포함)
      ⑤ 위 형식으로 반환
    """
    start = time.perf_counter()

    # ① 메뉴판에 없는 tool인가?
    if name not in TOOLS:
        result = {"ok": False, "tool": name, "error": {
            "code": "UNKNOWN_TOOL",
            "message": f"'{name}'라는 tool은 없습니다. 사용 가능: {', '.join(TOOLS.keys())}",
        }}

    else:
        tool = TOOLS[name]

        # ② 입력 검사
        problem = validate_args(tool["input_schema"], args)
        if problem is not None:
            result = {"ok": False, "tool": name, "error": {
                "code": "INVALID_ARGUMENT",
                "message": problem,
            }}

        else:
            # ③ 실행
            try:
                args = apply_defaults(tool["input_schema"], args)
                output = tool["func"](**args)
                result = {"ok": True, "tool": name, "result": output}
            except ToolError as e:
                result = {"ok": False, "tool": name, "error": {"code": e.code, "message": e.message}}
            except Exception:
                result = {"ok": False, "tool": name, "error": {
                    "code": "INTERNAL",
                    "message": "tool 실행 중 예상하지 못한 오류가 발생했습니다",
                }}

    # ④ 성공이든 실패든 기록
    duration_ms = int((time.perf_counter() - start) * 1000)
    err = result.get("error", {})
    save_tool_log(name, args, result["ok"], err.get("code"), err.get("message"), duration_ms)

    # ⑤ 반환
    return result
    raise NotImplementedError
