"""게시판 Agent.

판단은 코드, 글쓰기는 LLM:
- 유형 3개(중복 확인, 글쓰기 보조, 댓글 요약)는 코드가 tool 순서를 정한다.
- 게시판 질문(QUESTION)만 LLM이 tool을 고른다 -> run_question_loop().
DB를 쓰는 tool은 없다. Agent는 제안만 하고, 저장은 사용자가 화면에서 한다.
"""
import json
import logging
import time

from db import save_agent_run
from llm import generate
from tools import call_tool, list_tools  # tool은 call_tool()로만 부른다

MAX_STEPS = 5            # 한 번의 실행에서 tool 호출 최대 횟수
DUP_HIGH = 0.65          # 이 점수 이상이면 "중복 가능성 높음"
DUP_MID = 0.5            # 이 점수 이상이면 "비슷한 글 있음" (rag.MIN_SCORE와 같게)
RECENT_DETAIL = 3        # 프롬프트에 자세히 넣을 최근 단계 수

SUMMARY_LENGTH = 600
QUERY_LENGTH = 200       # search_posts의 query 최대 길이
TITLE_LENGTH = 100       # suggest_tags의 title 최대 길이

REPEAT_PREFIX = "같은 호출 반복 차단"
NOT_IMPLEMENTED_MESSAGE = "게시판 질문 Agent 반복문이 아직 구현되지 않았습니다"
# 매번 새 글로 올리는 게 맞는 카테고리: 중복 판정을 하지 않는다
NO_DUPLICATE_CATEGORIES = ["번개", "중고거래"]
NOT_APPLICABLE_REASON = "번개·중고거래는 매번 새 글로 올리는 게 맞아서 중복 판정을 하지 않았습니다"
LLM_ERROR_MESSAGE = "AI 서버에 연결할 수 없습니다. Ollama 실행 여부를 확인하세요"
FAILURE_NAMES = {"search_posts": "검색", "get_post": "글 읽기", "suggest_tags": "태그 추천"}


# ---------- 실행 기록 ----------

class AgentRun:
    """한 번의 실행 기록. 모든 tool 호출은 use_tool(), 모든 LLM 호출은 ask_llm()을 통해서만 한다."""

    def __init__(self, request: str, request_type: str):
        self.request = request
        self.request_type = request_type
        self.steps = []
        self.tools_used = []
        self.tool_calls = 0
        self.llm_calls = 0
        self.extra_errors = []   # 단계가 아닌 곳에서 난 오류
        self._headlines = {}     # 단계 번호 -> 한 줄 요약 (오래된 단계를 프롬프트에 넣을 때 쓴다)
        self._started = time.perf_counter()

    def _add_step(self, action, summary, tool=None, args=None, ok=True, error=None,
                  duration_ms=0, result=None):
        step = {
            "step": len(self.steps) + 1,
            "action": action,          # tool | llm | decide
            "tool": tool,
            "args": args,
            "ok": ok,
            "summary": summary,
            "error": error,
            "duration_ms": duration_ms,
            "result": result,          # 원문 전체. 저장만 하고 프롬프트에는 넣지 않는다
        }
        self.steps.append(step)
        return step

    def use_tool(self, name: str, args: dict) -> dict:
        # ① 한도를 넘으면 실행하지 않는다 (무한 호출 방지)
        if self.tool_calls >= MAX_STEPS:
            message = f"최대 tool 호출 횟수({MAX_STEPS}회)를 넘었습니다"
            response = {"ok": False, "tool": name,
                        "error": {"code": "MAX_STEPS", "message": message}}
            step = self._add_step("tool", summarize_result(response), tool=name, args=args,
                                  ok=False, error=message)
            self._headlines[step["step"]] = "실패(MAX_STEPS)"
            return response

        # ② 실행하면서 시간 측정
        started = time.perf_counter()
        response = call_tool(name, args)
        duration_ms = int((time.perf_counter() - started) * 1000)

        # ③ 짧은 요약으로 기록  ④ 호출 순서 기록
        step = self._add_step(
            "tool", summarize_result(response), tool=name, args=args, ok=response["ok"],
            error=None if response["ok"] else response["error"]["message"],
            duration_ms=duration_ms,
            result=response["result"] if response["ok"] else None,
        )
        self._headlines[step["step"]] = _headline(response)
        self.tools_used.append(name)
        self.tool_calls += 1
        return response

    def ask_llm(self, prompt: str, purpose: str, think: bool = False) -> str | None:
        started = time.perf_counter()
        self.llm_calls += 1
        text, error = None, None
        try:
            text = generate(prompt, think=think)
        except Exception as e:  # 연결 실패 등. 프로그램은 멈추지 않는다
            error = f"{LLM_ERROR_MESSAGE} ({type(e).__name__})"
        self._add_step("llm", purpose, ok=error is None, error=error,
                       duration_ms=int((time.perf_counter() - started) * 1000), result=text)
        return text

    def note(self, summary: str):
        """코드가 내린 판단을 기록한다 (분류 근거, 중복 판정 등)."""
        self._add_step("decide", summary)

    def history_for_prompt(self) -> str:
        """메모리 관리: 최근 tool 단계만 자세히, 그 이전은 한 줄씩."""
        tool_steps = [s for s in self.steps if s["action"] == "tool"]
        old_count = max(len(tool_steps) - RECENT_DETAIL, 0)

        lines = []
        for number, step in enumerate(tool_steps, start=1):
            if number <= old_count:
                lines.append(f"{number}단계: {step['tool']} → {self._headlines[step['step']]}")
            else:
                args = json.dumps(step["args"], ensure_ascii=False)
                lines.append(f"{number}단계: {step['tool']} {args}\n{step['summary'][:SUMMARY_LENGTH]}")

        # 마지막 tool 호출 뒤에 "반복 차단"이 있었으면 LLM에게 알려 준다
        last_tool = tool_steps[-1]["step"] if tool_steps else 0
        for step in self.steps[last_tool:]:
            if step["action"] == "decide" and step["summary"].startswith(REPEAT_PREFIX):
                lines.append(f"※ {step['summary']}\n"
                             "이미 호출한 도구다. 다른 입력을 쓰거나 final로 답하라")
                break
        return "\n".join(lines) if lines else "(아직 없음)"

    def errors(self) -> list[str]:
        failed = [f"{s['tool'] or s['action']}: {s['error']}" for s in self.steps if not s["ok"]]
        return failed + self.extra_errors

    def failure_note(self) -> str:
        """실패가 있으면 "(태그 추천 실패: …)" 형태의 문장. 없으면 빈 문자열."""
        notes = []
        for step in self.steps:
            if not step["ok"]:
                name = FAILURE_NAMES.get(step["tool"], "AI 생성")
                note = f"({name} 실패: {step['error']})"
                if note not in notes:
                    notes.append(note)
        return " ".join(notes)

    def finish(self, final: dict, ok: bool, stopped_reason: str) -> dict:
        duration_ms = int((time.perf_counter() - self._started) * 1000)
        try:
            save_agent_run(self.request, self.request_type, self.tools_used, self.steps, final,
                           ok, stopped_reason, self.tool_calls, self.llm_calls, duration_ms)
        except Exception as e:  # 기록에 실패해도 결과는 돌려준다
            logging.exception("agent_runs 저장 실패")
            self.extra_errors.append(f"실행 기록 저장 실패: {type(e).__name__}")
        return {
            "request_type": self.request_type,
            "ok": ok,
            "stopped_reason": stopped_reason,
            "final": final,
            "tools_used": self.tools_used,
            "steps": self.steps,
            "errors": self.errors(),
            "stats": {"tool_calls": self.tool_calls, "llm_calls": self.llm_calls,
                      "duration_ms": duration_ms},
        }


def summarize_result(result: dict) -> str:
    """tool 결과를 LLM과 로그용으로 짧게: 필요한 칸만, 최대 600자."""
    if not result["ok"]:
        text = f"실패({result['error']['code']}): {result['error']['message']}"
        return text[:SUMMARY_LENGTH]

    data = result["result"]
    if result["tool"] == "search_posts":
        parts = []
        for post in data["posts"]:
            score = "" if post["score"] is None else f" {post['score']:.2f}"
            parts.append(f"post_id {post['post_id']} 「{post['title']}」{score}")
        text = " / ".join(parts) or "글 0개 (조건에 맞는 글 없음)"
    elif result["tool"] == "get_post":
        comments = " / ".join(f"({c['lab']}) {c['body'][:60]}" for c in data["comments"])
        text = (f"「{data['title']}」 {data['body'][:200]} / "
                f"댓글 {len(data['comments'])}개: {comments}")
    elif result["tool"] == "suggest_tags":
        text = f"태그: {', '.join(data['tags'])}"
    else:
        text = json.dumps(data, ensure_ascii=False)
    return text[:SUMMARY_LENGTH]


def _headline(response):
    """오래된 단계를 한 줄로 줄일 때 쓰는 말."""
    if not response["ok"]:
        return f"실패({response['error']['code']})"
    data = response["result"]
    if response["tool"] == "search_posts":
        scores = [p["score"] for p in data["posts"] if p["score"] is not None]
        best = f" (최고 {max(scores):.2f})" if scores else ""
        return f"글 {data['count']}개 찾음{best}"
    if response["tool"] == "get_post":
        return f"글 {data['post_id']} 읽음 (댓글 {len(data['comments'])}개)"
    if response["tool"] == "suggest_tags":
        return f"태그 {len(data['tags'])}개 추천"
    return "성공"


def _extract_json(text):
    """텍스트의 첫 { 부터 마지막 } 까지를 읽는다. 실패하면 None."""
    if not text:
        return None
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end < start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        return None
    return data if isinstance(data, dict) else None


# ---------- 1. 요청 유형 분류 (LLM 없이 키워드 규칙) ----------

def classify(request: str, post_id: int | None) -> tuple[str, str]:
    """(유형, 근거). 위에서부터 순서대로 검사한다."""
    def found(words):
        return [word for word in words if word in request]

    if hits := found(["올려도", "중복", "비슷한 글", "이미 있"]):
        return "DUPLICATE_CHECK", f"키워드 {', '.join(hits)}"
    if post_id is not None and (hits := found(["댓글", "요약", "정리", "흐름"])):
        return "THREAD_SUMMARY", f"post_id 있음 + 키워드 {', '.join(hits)}"
    targets, verbs = found(["제목", "태그"]), found(["추천", "지어", "만들어"])
    if targets and verbs:
        return "WRITING_HELP", f"키워드 {', '.join(targets + verbs)}"
    return "QUESTION", "해당 키워드 없음"


# ---------- 2. 고정 계획 3개 (tool 순서는 코드가 정한다) ----------

def check_draft(run, title: str, body: str, category: str | None = None) -> dict:
    """글을 올리기 전 점검 (DUPLICATE_CHECK).

    카테고리 규칙: 번개·중고거래 = 판정 안 함, 자유 = 판정만, Q&A(또는 없음) = 판정 + 댓글 제안.
    """
    # 1) 비슷한 글 검색. query 최대 길이에 맞춰 자른다
    query = f"{title} {body[:200]}"[:QUERY_LENGTH]
    search = run.use_tool("search_posts", {"query": query, "limit": 5})
    posts = search["result"]["posts"] if search["ok"] else []

    # 2) 중복 판정은 코드가 한다
    related = [p for p in posts if p["score"] is not None and p["score"] >= DUP_MID]
    best = related[0]["score"] if related else 0
    if category in NO_DUPLICATE_CATEGORIES:
        duplicate, reason = "not_applicable", NOT_APPLICABLE_REASON
    elif best >= DUP_HIGH:
        duplicate, reason = "high", "거의 같은 내용의 글이 이미 있을 가능성이 높습니다."
    elif best >= DUP_MID:
        duplicate, reason = "medium", "비슷한 주제의 글이 있으니 먼저 확인해 보세요."
    else:
        duplicate, reason = "low", "비슷한 글을 찾지 못했습니다."
    if not search["ok"] and duplicate != "not_applicable":
        reason = "검색에 실패해 중복 여부를 확인하지 못했습니다."
    run.note(f"카테고리 {category or '없음(Q&A 규칙)'} → 중복 판정 {duplicate}: 관련 글 {len(related)}개, 최고 점수 {best:.3f} "
             f"(기준 high {DUP_HIGH} / medium {DUP_MID})")

    # 3) 상위 2개만 읽어서 댓글 수 확인
    related_posts = [
        {"post_id": p["post_id"], "title": p["title"], "score": p["score"], "comment_count": None}
        for p in related
    ]
    details = []
    for item in related_posts[:2]:
        response = run.use_tool("get_post", {"post_id": item["post_id"]})
        if response["ok"]:
            item["comment_count"] = len(response["result"]["comments"])
        details.append(summarize_result(response))

    # 4) 태그 추천
    tag_response = run.use_tool("suggest_tags", {"title": title, "body": body})
    tags = tag_response["result"]["tags"] if tag_response["ok"] else []

    # 5) 글쓰기(제목, 이유)는 LLM에게
    prompt = (
        "너는 게시판에 글을 올리기 전에 도와주는 도우미야.\n"
        '아래 JSON 한 개만 출력해. {"improved_title": "...", "reason": "..."}\n'
        "improved_title: 초안 내용이 잘 드러나는 제목 1개. 본문에 없는 정보(장소, 시간, 인원 등)는 추가하지 마.\n"
        "reason: 중복 등급이 왜 그런지 한국어 2문장. 아래에 없는 사실은 지어내지 마.\n\n"
        f"[초안 제목] {title}\n[초안 본문] {body[:500]}\n"
        f"[중복 등급] {duplicate}\n"
        f"[관련 글] {chr(10).join(details) or '없음'}"
    )
    answer = _extract_json(run.ask_llm(prompt, "개선된 제목과 판단 이유 작성"))
    improved_title = title
    if (answer and isinstance(answer.get("improved_title"), str)
            and isinstance(answer.get("reason"), str)
            and answer["improved_title"].strip() and answer["reason"].strip()):
        improved_title = answer["improved_title"].strip()[:TITLE_LENGTH]
        reason = answer["reason"].strip()
    else:
        run.note("LLM 답을 쓸 수 없어 원래 제목과 기본 문장을 사용")
    if duplicate == "not_applicable":  # 판정하지 않았으니 LLM이 쓴 이유는 쓰지 않는다
        reason = NOT_APPLICABLE_REASON

    # 6) 제안도 코드가 결정: 답이 달린 거의 같은 글이 있으면 댓글을 권한다 (자유는 항상 새 글)
    suggestion, target = "new_post", None
    if category != "자유" and duplicate == "high" and (related_posts[0]["comment_count"] or 0) >= 1:
        suggestion, target = "comment", related_posts[0]["post_id"]
    run.note(f"제안: {suggestion}" + (f" (글 {target})" if target else ""))

    if note := run.failure_note():
        reason = f"{reason} {note}"
    return {
        "duplicate": duplicate,
        "reason": reason,
        "related_posts": related_posts,
        "suggestion": suggestion,
        "suggestion_target": target,
        "improved_title": improved_title,
        "suggested_tags": tags,
    }


def writing_help(run, title: str, body: str) -> dict:
    """태그와 제목 후보 (WRITING_HELP)."""
    tag_response = run.use_tool("suggest_tags", {"title": title, "body": body})
    tags = tag_response["result"]["tags"] if tag_response["ok"] else []

    prompt = (
        "아래 게시글 초안에 어울리는 제목 후보 2개를 지어.\n"
        '아래 JSON 한 개만 출력해. {"title_candidates": ["...", "..."]}\n\n'
        f"[초안 본문] {body[:1000]}"
    )
    answer = _extract_json(run.ask_llm(prompt, "제목 후보 작성"))
    candidates = answer.get("title_candidates") if answer else None
    if not isinstance(candidates, list):
        candidates = []
    candidates = [c.strip()[:TITLE_LENGTH] for c in candidates if isinstance(c, str) and c.strip()][:2]

    final = {"title_candidates": candidates, "suggested_tags": tags}
    if not candidates:
        final["note"] = "제목 후보를 만들지 못했습니다. 다시 시도하세요"
    if note := run.failure_note():
        final["note"] = note
    return final


def summarize_thread(run, post_id: int) -> dict:
    """댓글 흐름 요약 (THREAD_SUMMARY). final에 "error"가 있으면 실패다."""
    response = run.use_tool("get_post", {"post_id": post_id})
    if not response["ok"]:
        message = response["error"]["message"]
        return {"post_id": post_id, "title": None,
                "summary": f"글을 읽지 못했습니다. {message}", "error": message}

    post = response["result"]
    final = {"post_id": post["post_id"], "title": post["title"]}
    if not post["comments"]:
        run.note("댓글이 없어 LLM을 호출하지 않음")
        final["summary"] = "댓글이 없습니다"
        return final

    comments = "\n".join(f"- ({c['lab']}) {c['body']}" for c in post["comments"])
    prompt = (
        "아래 게시글의 댓글 흐름을 한국어 3~4문장으로 요약해.\n"
        "어떤 랩이 어떤 의견을 냈는지, 결론이 무엇인지 써. 댓글에 없는 내용은 지어내지 마.\n\n"
        f"[제목] {post['title']}\n[본문] {post['body'][:500]}\n[댓글]\n{comments}"
    )
    text = run.ask_llm(prompt, "댓글 흐름 요약")
    if not text or not text.strip():
        final["summary"] = f"요약을 만들지 못했습니다. {run.failure_note()}".strip()
        final["error"] = final["summary"]
        return final
    final["summary"] = text.strip()
    if post.get("truncated"):
        final["note"] = "내용이 길어 일부만 읽고 요약했습니다"
    return final


# ---------- 3. 게시판 질문: LLM이 tool을 고른다 ----------

def build_step_prompt(question: str, history: str) -> str:
    """한 바퀴마다 LLM에게 보낼 프롬프트. 목표(질문)를 항상 맨 위에 둔다."""
    tool_lines = []
    for tool in list_tools():
        schema = tool["input_schema"]
        inputs = []
        for name, rule in schema["properties"].items():
            kind = "|".join(rule["enum"]) if "enum" in rule else rule["type"]
            required = ", 필수" if name in schema["required"] else ""
            inputs.append(f"{name}({kind}{required})")
        tool_lines.append(f"- {tool['name']}: {tool['description']}\n  입력: {', '.join(inputs)}")

    return (
        f"[목표] {question}\n\n"
        "[규칙]\n"
        "- 번개는 즉석 소모임 모집 글이다\n"
        f"- 점수 {DUP_MID} 미만 글은 관련 없음\n"
        "- 게시글에 없는 사실은 지어내지 마\n"
        "- 도구가 실패하면 오류 메시지를 읽고 입력을 고치거나 다른 방법을 써라\n"
        "- 질문에 없는 조건(랩, 기간 등)은 마음대로 붙이지 마.\n"
        "- 검색 결과가 0개면 조건을 줄여서 한 번 더 검색해. 결과를 찾았으면 바로 final\n\n"
        "[도구]\n" + "\n".join(tool_lines) + "\n\n"
        f"[지금까지 한 일]\n{history}\n\n"
        "[출력 형식] 아래 둘 중 JSON 한 개만 출력해. 다른 말은 하지 마.\n"
        '{"action": "tool", "tool": "search_posts", "args": {"query": "..."}}\n'
        '{"action": "final", "answer": "..."}'
    )


def force_final_prompt(question: str, history: str) -> str:
    """tool 한도에 닿았을 때 쓰는 프롬프트. 답은 JSON이 아니라 문장으로 받는다."""
    return (
        f"[목표] {question}\n\n"
        "도구를 더 쓸 수 없다. 지금까지 알아낸 것만으로 답하라. "
        "실패한 부분이 있으면 이유를 말하라.\n"
        "게시글에 없는 사실은 지어내지 마. 한국어 답변 문장만 출력해.\n\n"
        f"[지금까지 한 일]\n{history}"
    )


def parse_action(text: str) -> dict | None:
    """LLM 답에서 행동을 읽는다. 형식이 틀리면 None."""
    action = _extract_json(text)
    if action is None:
        return None
    if action.get("action") == "tool":
        if isinstance(action.get("tool"), str) and isinstance(action.get("args"), dict):
            return action
    elif action.get("action") == "final":
        if isinstance(action.get("answer"), str):
            return action
    return None


def run_question_loop(run, question):
    MAX_ROUNDS = MAX_STEPS + 2      # 바퀴 수 상한 (같은 호출 차단 시 무한 반복 방지)
    called = set()                  # 이미 호출한 (tool, 입력) 기록
    parse_fail = 0                  # 해석 실패 연속 횟수
    last_empty = False              # 마지막 검색 결과가 0개였나?
    last_search_args = None         # 마지막 검색에 쓴 입력
    retried = False                 # 0개 때문에 이미 코드가 재검색했나?

    for _ in range(MAX_ROUNDS):
        # ① 프롬프트 조립 → LLM에게 다음 행동 묻기 (목표는 매번 맨 위에)
        prompt = build_step_prompt(question, run.history_for_prompt())
        text = run.ask_llm(prompt, purpose="다음 행동 선택")
        if text is None:
            return {"answer": "AI 서버에 연결하지 못했습니다. Ollama 실행 여부를 확인하세요."}, "error"

        # ② LLM 답 해석
        action = parse_action(text)
        if action is None:
            parse_fail += 1
            run.note(f"LLM 답을 해석하지 못함 ({parse_fail}회 연속)")
            if parse_fail >= 2:
                return {"answer": "AI의 답을 해석하지 못해 중단했습니다. 질문을 바꿔 다시 시도해 주세요."}, "parse_error"
            continue
        parse_fail = 0

        # ③ 최종 답이면 끝. 단, 두 경우는 코드가 막음
        if action["action"] == "final":
            # 도구를 한 번도 안 썼으면 거부 (PDF: tool 최소 1회)
            if run.tool_calls == 0:
                run.note("도구를 쓰지 않고 답하려 해서 거부함. 먼저 search_posts로 게시판을 확인하라")
                continue
            # 검색 결과가 0개인데 끝내려 하면 → 코드가 직접 조건을 줄여 한 번 재검색
            if last_empty and not retried:
                retried = True
                relaxed = dict(last_search_args or {})
                relaxed.pop("lab", None)
                relaxed.pop("days", None)
                if "query" not in relaxed:
                    relaxed["query"] = question
                run.note(f"검색 결과 0개 → 코드가 조건을 줄여 재검색: {relaxed}")
                res = run.use_tool("search_posts", relaxed)
                called.add(("search_posts", json.dumps(relaxed, sort_keys=True, ensure_ascii=False)))
                last_search_args = relaxed

                # 재검색으로 관련 글을 찾았으면 → 그 글만 넣은 깨끗한 프롬프트로 답 받기
                found = []
                if res.get("ok"):
                    for p in res["result"]["posts"]:
                        if p.get("score") is not None and p["score"] >= DUP_MID:
                            found.append(p)
                if found:
                    lines = ""
                    for p in found:
                        lines += f"[글 {p['post_id']}] {p['title']} ({p['category']}, {p['lab']}, {p['created_at'][:10]}): {p['snippet']}\n"
                    answer = run.ask_llm(
                        "아래 게시글만 근거로 질문에 한국어 2~3문장으로 답해. 글 번호를 함께 말해. 게시글에 없는 사실은 지어내지 마.\n\n"
                        f"[질문] {question}\n\n[게시글]\n{lines}",
                        purpose="재검색 결과로 답변",
                    )
                    return {"answer": answer or lines}, "final"

                last_empty = res.get("ok") and res["result"]["count"] == 0
                continue
        # ④ 같은 호출 반복 차단
        key = (action["tool"], json.dumps(action["args"], sort_keys=True, ensure_ascii=False))
        if key in called:
            run.note(f"같은 호출 반복 차단: {action['tool']} {action['args']}. 이미 호출한 도구다. 다른 입력을 쓰거나 final로 답하라")
            continue
        called.add(key)

        # ⑤ 도구 실행 (실패해도 결과가 기록돼서 다음 판단에 반영됨)
        res = run.use_tool(action["tool"], action["args"])
        if action["tool"] == "search_posts":
            last_search_args = action["args"]
            last_empty = res.get("ok") and res["result"]["count"] == 0
        else:
            last_empty = False

        # ⑥ tool 한도에 닿으면 반복 종료
        if run.tool_calls >= MAX_STEPS:
            break

    # ⑦ 강제 마무리: JSON이 아니라 문장 → parse_action에 넣지 않음
    text = run.ask_llm(force_final_prompt(question, run.history_for_prompt()), purpose="강제 마무리 답변")
    return {"answer": text or "도구 사용 한도에 도달해 답변을 완성하지 못했습니다."}, "max_steps"


# ---------- 4. 진입점 ----------

def run_agent(request="", post_id=None, title="", body="", mode="auto", category=None) -> dict:
    request, title, body = request.strip(), title.strip(), body.strip()

    if mode == "check":
        run = AgentRun(f"{title} {body[:100]}", "DUPLICATE_CHECK")
        run.note("유형 DUPLICATE_CHECK: mode=check라서 분류하지 않음")
    else:
        request_type, reason = classify(request, post_id)
        run = AgentRun(request, request_type)
        run.note(f"유형 {request_type}: {reason}")
        # 제목·본문 칸이 없으면 요청 문장을 초안으로 쓴다
        body = body or request
        title = title or body[:TITLE_LENGTH]

    final, ok, stopped_reason = {}, True, "done"
    try:
        if run.request_type == "DUPLICATE_CHECK":
            final = check_draft(run, title, body, category)
            ok = not run.errors()
        elif run.request_type == "WRITING_HELP":
            final = writing_help(run, title, body)
            ok = not run.errors()
        elif run.request_type == "THREAD_SUMMARY":
            if post_id is None:
                message = "요약할 글의 post_id가 필요합니다"
                run.extra_errors.append(message)
                final = {"post_id": None, "title": None, "summary": message, "error": message}
            else:
                final = summarize_thread(run, post_id)
            if "error" in final:
                ok, stopped_reason = False, "error"
        else:
            try:
                final, stopped_reason = run_question_loop(run, request)
                ok = stopped_reason != "parse_error"
                if note := run.failure_note():
                    final["note"] = note
            except NotImplementedError:
                run.extra_errors.append(NOT_IMPLEMENTED_MESSAGE)
                final, ok, stopped_reason = {"answer": NOT_IMPLEMENTED_MESSAGE}, False, "error"
    except Exception as e:  # 예상 못 한 오류가 나도 서버는 죽지 않고 결과를 돌려준다
        logging.exception("Agent 실행 실패")
        message = f"실행 중 오류가 발생했습니다 ({type(e).__name__})"
        run.extra_errors.append(message)
        final, ok, stopped_reason = {"error": message}, False, "error"

    return run.finish(final, ok, stopped_reason)
