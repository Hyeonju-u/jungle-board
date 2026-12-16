"""게시판 tool 3개를 MCP 서버(stdio)로 노출한다.

실행: python mcp_server/server.py   (보통은 MCP 클라이언트가 띄운다)

저수준 Server를 쓰는 이유: tools.list_tools()의 스키마를 그대로 넘기고,
입력 검사는 SDK가 아니라 tools.call_tool()이 하게 하려고.
주의: stdout은 MCP 메시지가 오가는 통로라서 print()를 쓰면 안 된다.
"""
import json
import sys
from pathlib import Path

# 어느 폴더에서 실행해도 프로젝트 모듈과 .env를 찾게 한다 (board.db는 db.py가 절대 경로로 연다)
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv  # noqa: E402

load_dotenv(ROOT / ".env")  # llm.py가 환경변수를 읽기 전에 먼저 불러온다

import anyio  # noqa: E402
from mcp import types  # noqa: E402
from mcp.server import Server  # noqa: E402
from mcp.server.stdio import stdio_server  # noqa: E402

from db import create_tables, get_connection  # noqa: E402
from tools import call_tool, list_tools  # noqa: E402


async def handle_list_tools(context, params) -> types.ListToolsResult:
    return types.ListToolsResult(tools=[
        types.Tool(name=t["name"], description=t["description"], input_schema=t["input_schema"])
        for t in list_tools()
    ])


async def handle_call_tool(context, params) -> types.CallToolResult:
    # call_tool()은 일반 함수라 오래 걸릴 수 있다. 서버가 멈추지 않게 별도 스레드에서 실행
    response = await anyio.to_thread.run_sync(call_tool, params.name, params.arguments or {})

    # 실패는 is_error=True로 알리고, 에러 코드와 메시지를 그대로 담는다
    payload = response["result"] if response["ok"] else response["error"]
    return types.CallToolResult(
        content=[types.TextContent(type="text", text=json.dumps(payload, ensure_ascii=False))],
        is_error=not response["ok"],
    )


server = Server("jungle-board", on_list_tools=handle_list_tools, on_call_tool=handle_call_tool)


async def main():
    conn = get_connection()
    create_tables(conn)  # tool_logs 테이블이 없으면 call_tool의 기록이 실패한다
    conn.close()

    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    anyio.run(main)
