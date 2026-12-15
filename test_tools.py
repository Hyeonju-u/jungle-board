"""call_tool()을 순서대로 호출해 보는 테스트 스크립트.

실행: python test_tools.py   (Ollama가 실행 중이고 색인이 되어 있어야 한다)
"""
import json
import sys

from db import create_tables, get_connection, get_recent_tool_logs
from tools import call_tool, list_tools

# (번호, tool 이름, 입력, 기대하는 결과: "ok" 또는 오류 코드)
CASES = [
    (2, "search_posts", {"query": "프로세스나 스레드를 바꿀 때 생기는 문맥 교환 비용"}, "ok"),
    (3, "search_posts", {"category": "번개", "limit": 3}, "ok"),
    (4, "get_post", {"post_id": 1}, "ok"),
    (5, "suggest_tags", {"title": "게임잼 후기",
                         "body": "유니티로 2D 플랫포머를 만들었는데 점프 판정이 계속 씹혔어요"}, "ok"),
    (6, "delete_post", {"post_id": 1}, "UNKNOWN_TOOL"),
    (7, "get_post", {}, "INVALID_ARGUMENT"),
    (8, "search_posts", {"category": "게임평가"}, "INVALID_ARGUMENT"),
    (9, "search_posts", {"limit": 50}, "INVALID_ARGUMENT"),
    (10, "search_posts", {"keyword": "키보드"}, "INVALID_ARGUMENT"),
    (11, "get_post", {"post_id": "1"}, "INVALID_ARGUMENT"),
    (12, "get_post", {"post_id": 9999}, "NOT_FOUND"),
]


def pretty(data):
    return json.dumps(data, ensure_ascii=False, indent=2)


def run():
    conn = get_connection()
    create_tables(conn)  # 예전에 만든 DB에는 tool_logs 테이블이 없을 수 있다
    conn.close()

    print("===== 1. list_tools() =====")
    print(pretty(list_tools()))

    passed = 0
    for number, name, args, expected in CASES:
        print(f"\n===== {number}. {name} {json.dumps(args, ensure_ascii=False)} =====")
        response = call_tool(name, args)
        actual = "ok" if response["ok"] else response["error"]["code"]
        print(pretty(response))
        print(f"{'✅' if actual == expected else '❌'} 기대: {expected} / 실제: {actual}")
        passed += actual == expected

    print("\n===== 13. get_recent_tool_logs(12) =====")
    for log in get_recent_tool_logs(12):  # 새 것부터 나온다
        result = "ok" if log["ok"] else log["error_code"]
        print(f"#{log['id']} {log['tool_name']:13} {result:17} {log['duration_ms']:6}ms {log['input_json'][:60]}")

    print(f"\n기대대로 동작: {passed}/{len(CASES)}")


if __name__ == "__main__":
    try:
        run()
    except NotImplementedError:
        print("\ncall_tool()을 먼저 구현하세요")
        sys.exit(1)
