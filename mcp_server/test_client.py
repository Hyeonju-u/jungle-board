"""공식 SDK 클라이언트로 서버를 stdio로 띄워 tool을 호출해 본다.

실행: python mcp_server/test_client.py   (Ollama가 실행 중이고 색인이 되어 있어야 한다)
"""
import asyncio
import json
import sys
import tempfile
from pathlib import Path

from mcp import Client, StdioServerParameters

SERVER = Path(__file__).resolve().parent / "server.py"


def report(passed, label, detail):
    print(f"{'PASS' if passed else 'FAIL'}  {label}\n      {detail}")
    return passed


async def call(client, name, args):
    """(실패 여부, 내용 dict)를 돌려준다."""
    result = await client.call_tool(name, args)
    return result.is_error, json.loads(result.content[0].text)


async def main():
    results = []
    # 작업 디렉터리에 기대지 않는지 보려고 다른 폴더에서 서버를 띄운다
    with tempfile.TemporaryDirectory() as elsewhere:
        params = StdioServerParameters(command=sys.executable, args=[str(SERVER)], cwd=elsewhere)
        async with Client(params) as client:
            names = [t.name for t in (await client.list_tools()).tools]
            results.append(report(
                sorted(names) == ["get_post", "search_posts", "suggest_tags"],
                "list_tools: 도구 3개", names))

            is_error, data = await call(client, "search_posts", {"query": "프로세스 스레드"})
            results.append(report(
                not is_error and data["count"] > 0, 'search_posts {"query": "프로세스 스레드"}',
                [(p["post_id"], p["score"]) for p in data.get("posts", [])] or data))

            is_error, data = await call(client, "get_post", {"post_id": 99999})
            results.append(report(
                is_error and data.get("code") == "NOT_FOUND",
                'get_post {"post_id": 99999} → NOT_FOUND', data))

            is_error, data = await call(client, "search_posts", {"limit": "abc"})
            results.append(report(
                is_error and data.get("code") == "INVALID_ARGUMENT",
                'search_posts {"limit": "abc"} → INVALID_ARGUMENT', data))

    print(f"\n{sum(results)}/{len(results)} PASS")
    return all(results)


if __name__ == "__main__":
    sys.exit(0 if asyncio.run(main()) else 1)
