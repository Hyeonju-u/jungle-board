"""Agent 통합 시나리오 테스트.

실행: python test_agent.py   (Ollama가 실행 중이고 색인이 되어 있어야 한다)
"""
import json

from agent import run_agent
from db import create_tables, get_connection, get_recent_agent_runs

CASES = [
    (1, {"mode": "check", "title": "프로세스랑 스레드 전환 비용",
         "body": "프로세스와 스레드 차이를 공부했는데 문맥 교환 비용이 아직 헷갈립니다. 이 질문을 올려도 될까요?"}),
    (2, {"mode": "check", "title": "오늘 저녁 볼링 번개", "body": "8시에 볼링 치실 분 4명 구해요",
         "category": "번개"}),
    # 한계 사례: 같은 볼링 글을 Q&A로 보내면 보드게임 번개 글과 비슷해서 high가 나온다
    ("2-한계", {"mode": "check", "title": "오늘 저녁 볼링 번개", "body": "8시에 볼링 치실 분 4명 구해요",
              "category": "Q&A"}),
    (3, {"request": "이 글 제목이랑 태그 추천해줘: 유니티 점프 판정이 씹혀요"}),
    (4, {"request": "이 글 댓글 흐름 정리해줘", "post_id": 1}),
    (5, {"request": "댓글 요약해줘", "post_id": 9999}),
    (6, {"request": "요즘 키보드 파는 사람 있어?"}),
]


def check(number, result):
    """명세의 기대 결과와 맞는지 확인한다."""
    final, kind = result["final"], result["request_type"]
    if number == 1:
        related = {p["post_id"] for p in final.get("related_posts", [])}
        return (kind == "DUPLICATE_CHECK" and final["duplicate"] in ("high", "medium")
                and bool(related & {1, 17, 8})
                and {"search_posts", "get_post", "suggest_tags"} <= set(result["tools_used"]))
    if number == 2:
        return final.get("duplicate") == "not_applicable" and final.get("suggestion") == "new_post"
    if number == "2-한계":  # 원하는 결과가 아니라, 지금의 한계를 기록해 두는 것
        return final.get("duplicate") == "high"
    if number == 3:
        return kind == "WRITING_HELP"
    if number == 4:
        return kind == "THREAD_SUMMARY" and result["ok"]
    if number == 5:
        return (kind == "THREAD_SUMMARY" and not result["ok"]
                and any("9999" in message for message in result["errors"]))
    # 6번: 반복문을 아직 안 만들었으면 오류 메시지가 있어야 하고, 만들었으면 성공해야 한다
    not_yet = any("아직 구현되지 않았습니다" in message for message in result["errors"])
    return kind == "QUESTION" and (not_yet or result["ok"])


def main():
    conn = get_connection()
    create_tables(conn)  # 예전에 만든 DB에는 agent_runs 테이블이 없을 수 있다
    conn.close()

    passed = 0
    for number, args in CASES:
        print(f"\n===== {number}. {json.dumps(args, ensure_ascii=False)}")
        result = run_agent(**args)
        print(f"유형: {result['request_type']} / ok: {result['ok']}")
        print(f"final: {json.dumps(result['final'], ensure_ascii=False)}")
        print(f"tools_used={result['tools_used']} stats={result['stats']} "
              f"stopped_reason={result['stopped_reason']} errors={result['errors']}")
        ok = check(number, result)
        print("✅ 기대대로" if ok else "❌ 기대와 다름")
        passed += ok

    print(f"\n===== 7. get_recent_agent_runs({len(CASES)})")
    for run in get_recent_agent_runs(len(CASES)):  # 새 것부터 나온다
        print(f"#{run['id']} {run['request_type']:16} {run['stopped_reason']:12} "
              f"tool {run['tool_calls']} · LLM {run['llm_calls']} · {run['duration_ms']}ms")

    print(f"\n기대대로 동작: {passed}/{len(CASES)}")


if __name__ == "__main__":
    main()
