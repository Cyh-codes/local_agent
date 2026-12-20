"""
mcp_server.py - LocalDesk Agent 标准 MCP (Model Context Protocol) 服务端（JSON-RPC 2.0 over stdio）

核心设计（面试高频考点：Function Calling vs MCP）：
- Function Calling 解决单模型“怎么调工具”；MCP 是开放的客户端/服务端标准协议，
  让 Claude Desktop、Cursor、Antigravity 等任意 MCP Host 像插拔 USB 一样统一复用本地工具。
- 零第三方重型 SDK 依赖，约 120 行纯标准库实现 MCP 2024-11-05 核心握手与调度：
  1. `initialize` / `notifications/initialized` / `ping`
  2. `tools/list`：自动将 LOCAL_DESK_TOOLS 转换为标准 MCP Tool InputSchema（过滤内部 finish 工具）
  3. `tools/call`：直接复用 LocalDeskEnvironment.execute()，100% 继承物理沙箱、2PC 预检、
     Head-Tail 6000 字符截断与 batch_id 批次原子 Undo 保护！

运行方式：
  python mcp_server.py --root .
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any, TextIO

from environment import LocalDeskEnvironment
from model_client import LOCAL_DESK_TOOLS

MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "localdesk-agent-mcp", "version": "1.0.0"}


def build_mcp_tool_definitions() -> list[dict[str, Any]]:
    """将内部 OpenAI Tool Schema 适配为标准 MCP Tool 定义（排除 Agent 内部退出信号 finish）。"""
    mcp_tools = []
    for entry in LOCAL_DESK_TOOLS:
        fn = entry.get("function", {})
        name = fn.get("name")
        if not name or name == "finish":
            continue
        mcp_tools.append(
            {
                "name": name,
                "description": fn.get("description", ""),
                "inputSchema": fn.get("parameters", {"type": "object", "properties": {}}),
            }
        )
    return mcp_tools


class LocalDeskMCPServer:
    """标准 MCP JSON-RPC 2.0 协议分发器，底层直连受沙箱保护的 LocalDeskEnvironment。"""

    def __init__(self, env: LocalDeskEnvironment):
        self.env = env
        self.tools = build_mcp_tool_definitions()

    def handle_request(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """处理单条 JSON-RPC 2.0 请求；通知类消息（无 id）按规范返回 None。"""
        req_id = message.get("id")
        method = message.get("method", "")
        params = message.get("params") or {}

        # JSON-RPC 2.0 通知（如 notifications/initialized）无需回包
        if req_id is None and method.startswith("notifications/"):
            return None

        if method == "initialize":
            return self._ok(
                req_id,
                {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {}},
                    "serverInfo": SERVER_INFO,
                },
            )

        if method == "ping":
            return self._ok(req_id, {})

        if method == "tools/list":
            return self._ok(req_id, {"tools": self.tools})

        if method == "tools/call":
            tool_name = params.get("name")
            arguments = params.get("arguments") or {}
            if not tool_name or tool_name == "finish":
                return self._error(req_id, -32602, f"Invalid or unsupported MCP tool: {tool_name}")

            exec_res = self.env.execute({"name": tool_name, "arguments": arguments})
            is_error = exec_res["returncode"] != 0
            text = exec_res["exception_info"] if is_error else exec_res["output"]
            return self._ok(
                req_id,
                {
                    "content": [{"type": "text", "text": text}],
                    "isError": is_error,
                },
            )

        return self._error(req_id, -32601, f"Method not found: {method}")

    @staticmethod
    def _ok(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _error(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}

    def serve_stdio(self, stdin: TextIO = sys.stdin, stdout: TextIO = sys.stdout) -> None:
        """按行读写 JSON-RPC 2.0（MCP stdio 传输层规范）。"""
        for raw_line in stdin:
            line = raw_line.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except ValueError as exc:
                resp = self._error(None, -32700, f"Parse error: {exc}")
            else:
                resp = self.handle_request(req)

            if resp is not None:
                stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
                stdout.flush()


def main() -> None:
    parser = argparse.ArgumentParser(description="LocalDesk Agent MCP stdio server")
    parser.add_argument("--root", default=".", help="Sandboxed workspace root directory")
    args = parser.parse_args()

    env = LocalDeskEnvironment(root_dir=Path(args.root).resolve())
    server = LocalDeskMCPServer(env=env)
    server.serve_stdio()


if __name__ == "__main__":
    main()
