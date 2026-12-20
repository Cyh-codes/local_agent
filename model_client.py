"""
model_client.py - 本地 7B 模型通信适配层（原生 OpenAI 兼容 Function Calling）

核心特性：
1. 独立 Tool Schema 定义（11 个核心工具参数天然隔离，消除巨型 JSON 字段冗余）。
2. 超时重试机制（指数退避，仅对瞬态网络超时 / 连接抖动 / 5xx 重试，4xx 立即失败）。
3. 流式输出支持（stream=True + on_token 回调，兼容思考文本与分片 tool_calls 重组）。
4. 严格 tool_calls 契约校验：空工具调用或畸形 JSON 参数均抛出 FormatError 引导 Agent 自愈。
"""

import json
import os
import time
from typing import Any, Callable, Optional

import requests

from exceptions import FormatError

LOCAL_DESK_TOOLS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "scan_directory",
            "description": "扫描沙箱内指定目录下的文件和文件夹元数据，支持后缀过滤",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_path": {"type": "string", "description": "目标目录路径，默认为 '.'"},
                    "filter_ext": {"type": "string", "description": "可选后缀过滤，如 '.py'、'.md'，不限留空 ''"},
                },
                "required": ["target_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "安全读取文本文件，支持按行切片翻页或关键词行级检索（防上下文爆炸）",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_path": {"type": "string", "description": "要读取的目标文件路径"},
                    "line_start": {"type": "integer", "description": "起始行号（从 1 开始），默认 1"},
                    "line_count": {"type": "integer", "description": "读取行数（默认 60 行）"},
                    "keyword": {"type": "string", "description": "可选关键词过滤（仅返回命中行），不限留空 ''"},
                },
                "required": ["target_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "新建文件或安全覆盖写入文本文件（覆盖前自动快照备份并纳入 Undo 批次事务）",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_path": {"type": "string", "description": "目标文件路径"},
                    "file_content": {"type": "string", "description": "完整文本正文内容"},
                },
                "required": ["target_path", "file_content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "rename_file",
            "description": "单文件安全重命名或移动（支持跨盘符，自动记入 Undo 批次事务）",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_path": {"type": "string", "description": "源文件路径"},
                    "dst_path": {"type": "string", "description": "目标新路径"},
                },
                "required": ["target_path", "dst_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "batch_rename",
            "description": "两阶段预检（All-or-Nothing）单步批量重命名/移动多个文件，共享 batch_id 原子回滚",
            "parameters": {
                "type": "object",
                "properties": {
                    "rename_mappings": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "src": {"type": "string", "description": "源文件路径"},
                                "dst": {"type": "string", "description": "目标新路径"},
                            },
                            "required": ["src", "dst"],
                        },
                        "description": "重命名映射列表，如 [{'src': 'a.txt', 'dst': 'b.txt'}]",
                    }
                },
                "required": ["rename_mappings"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "find_duplicates",
            "description": "使用 8KB 分块流式 SHA-256 查重，返回所有内容完全相同的重复文件组",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_path": {"type": "string", "description": "查重目录路径，默认 '.'"},
                },
                "required": ["target_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "clean_duplicates",
            "description": "清理重复文件副本（移入回收站），支持 dry_run 预览模式与上层确认回调",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_path": {"type": "string", "description": "目标目录路径，默认 '.'"},
                    "dry_run": {"type": "boolean", "description": "为 true 时仅预览不删除；为 false 时触发确认后移入回收站"},
                },
                "required": ["target_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "undo",
            "description": "按 LIFO 栈顺序原子回滚最近一个已提交的文件操作批次（含三道安检）",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "sync_obsidian",
            "description": "通过独立 Vault 挂载沙箱将复盘笔记无损追加至 Obsidian Daily_Reports",
            "parameters": {
                "type": "object",
                "properties": {
                    "note_content": {"type": "string", "description": "待追加的 Markdown 笔记正文"},
                    "date_str": {"type": "string", "description": "可选日期 YYYY-MM-DD，默认当天"},
                },
                "required": ["note_content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "generate_git_report",
            "description": "基于 git log --numstat 真实提交证据链生成结构化 Markdown 日报摘要",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_path": {"type": "string", "description": "Git 仓库路径，默认 '.'"},
                    "since": {"type": "string", "description": "时间范围，如 'today'、'yesterday' 或留空取最近 5 条"},
                },
                "required": ["target_path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish",
            "description": "当且仅当用户交付的目标已全部真实达成时调用，向用户提交最终结果汇报",
            "parameters": {
                "type": "object",
                "properties": {
                    "final_answer": {"type": "string", "description": "面向用户的完整结果汇报"},
                },
                "required": ["final_answer"],
            },
        },
    },
]


class LocalModel:
    """OpenAI 兼容本地模型客户端（默认直连本地 Ollama /v1/chat/completions）。"""

    def __init__(
        self,
        model_name: str = "qwen2.5-coder:7b",
        base_url: str | None = None,
        api_key: str | None = None,
        timeout: float = 120.0,
        max_retries: int = 2,
        retry_backoff: float = 0.5,
        stream: bool = False,
        on_token: Optional[Callable[[str], None]] = None,
        mock_handler: Optional[Callable[[list[dict[str, Any]], list[dict]], dict]] = None,
    ):
        resolved_base = (
            base_url
            or os.getenv("LOCAL_LLM_BASE_URL")
            or os.getenv("OLLAMA_BASE_URL")
            or "http://localhost:11434"
        ).rstrip("/")
        self.model_name = model_name
        self.base_url = resolved_base
        self.api_url = (
            f"{resolved_base}/chat/completions"
            if resolved_base.endswith("/v1")
            else f"{resolved_base}/v1/chat/completions"
        )
        self.api_key = api_key or os.getenv("LOCAL_LLM_API_KEY", "ollama")
        self.timeout = timeout
        self.max_retries = max(0, max_retries)
        self.retry_backoff = max(0.0, retry_backoff)
        self.stream = stream
        self.on_token = on_token
        self.mock_handler = mock_handler
        self.last_call_telemetry: dict[str, Any] = {}

    def _headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        return headers

    def _parse_stream_response(
        self, resp: requests.Response, started_at: float
    ) -> tuple[dict[str, Any], float | None, dict[str, int]]:
        """解析 OpenAI 兼容 SSE 流式响应，重组 content / tool_calls 并采集 TTFT 与 Token 用量。"""
        content_parts: list[str] = []
        tool_call_buckets: dict[int, dict[str, Any]] = {}
        ttft_ms: float | None = None
        usage: dict[str, int] = {}

        for raw_line in resp.iter_lines(decode_unicode=True):
            if not raw_line:
                continue
            line = raw_line.strip()
            if not line.startswith("data:"):
                continue
            data_str = line.removeprefix("data:").strip()
            if data_str == "[DONE]":
                break

            try:
                chunk = json.loads(data_str)
            except ValueError:
                continue

            if isinstance(chunk.get("usage"), dict):
                u = chunk["usage"]
                usage = {
                    "prompt_tokens": int(u.get("prompt_tokens", 0)),
                    "completion_tokens": int(u.get("completion_tokens", 0)),
                    "total_tokens": int(u.get("total_tokens", 0)),
                }

            choices = chunk.get("choices") or []
            if not choices:
                continue
            delta = choices[0].get("delta") or {}

            text_piece = delta.get("content")
            if text_piece:
                if ttft_ms is None:
                    ttft_ms = round((time.perf_counter() - started_at) * 1000.0, 2)
                content_parts.append(text_piece)
                if self.on_token:
                    self.on_token(text_piece)

            for tc_delta in delta.get("tool_calls") or []:
                if ttft_ms is None:
                    ttft_ms = round((time.perf_counter() - started_at) * 1000.0, 2)
                idx = int(tc_delta.get("index", 0))
                bucket = tool_call_buckets.setdefault(
                    idx,
                    {
                        "id": tc_delta.get("id") or f"call_stream_{idx}",
                        "type": "function",
                        "function": {"name": "", "arguments": ""},
                    },
                )
                if tc_delta.get("id"):
                    bucket["id"] = tc_delta["id"]
                fn_delta = tc_delta.get("function") or {}
                if fn_delta.get("name"):
                    bucket["function"]["name"] += fn_delta["name"]
                if fn_delta.get("arguments"):
                    bucket["function"]["arguments"] += fn_delta["arguments"]

        message: dict[str, Any] = {
            "role": "assistant",
            "content": "".join(content_parts),
        }
        if tool_call_buckets:
            message["tool_calls"] = [tool_call_buckets[i] for i in sorted(tool_call_buckets)]
        return message, ttft_ms, usage

    def _extract_content_tool_call_fallback(self, message: dict[str, Any]) -> dict[str, Any] | None:
        """兼容部分端侧 Ollama 模型（如 qwen2.5-coder:7b）将 tool_call JSON 写入 message.content 的现象。
        仅接受结构严格的 {"name": <工具名>, "arguments": <dict|json str>} 对象；普通闲聊仍返回 None 触发 FormatError。
        """
        raw = (message.get("content") or "").strip()
        if not raw:
            return None
        candidate = raw
        if candidate.startswith("```"):
            lines = candidate.splitlines()
            if len(lines) >= 3 and lines[-1].strip() == "```":
                candidate = "\n".join(lines[1:-1]).strip()
        if not (candidate.startswith("{") and candidate.endswith("}")):
            return None
        try:
            obj = json.loads(candidate)
        except ValueError:
            return None
        if not isinstance(obj, dict):
            return None
        name = obj.get("name")
        if not isinstance(name, str) or not name.strip():
            return None
        known_tools = {t["function"]["name"] for t in LOCAL_DESK_TOOLS}
        if name.strip() not in known_tools:
            return None
        raw_args = obj.get("arguments", obj.get("parameters", {}))
        if isinstance(raw_args, str):
            try:
                raw_args = json.loads(raw_args) if raw_args.strip() else {}
            except ValueError:
                return None
        if not isinstance(raw_args, dict):
            return None
        return {
            "id": "call_content_fallback_0",
            "type": "function",
            "function": {
                "name": name.strip(),
                "arguments": json.dumps(raw_args, ensure_ascii=False),
            },
        }

    def _validate_tool_calls(self, message: dict[str, Any]) -> dict[str, Any]:
        """强契约安检：确保返回至少一个 tool_call 且每个 function.arguments 为合法 JSON 对象。"""
        tool_calls = message.get("tool_calls") or []
        if not tool_calls:
            fallback_tc = self._extract_content_tool_call_fallback(message)
            if fallback_tc is not None:
                message = dict(message)
                message["tool_calls"] = [fallback_tc]
                tool_calls = message["tool_calls"]
                self.last_call_telemetry["fc_fallback"] = "content_json"
            else:
                raise FormatError(
                    message="你的上一条回复没有调用任何工具！请严格通过 tool_calls 触发具体工具；若任务已完成请调用 finish 工具。",
                    extra={"raw_content": message.get("content", "")},
                )

        for tc in tool_calls:
            fn = tc.get("function") if isinstance(tc, dict) else None
            if not isinstance(fn, dict) or not fn.get("name"):
                raise FormatError(
                    message="tool_calls 缺少合法的 function.name 字段。",
                    extra={"tool_call": tc},
                )
            raw_args = fn.get("arguments", "{}")
            if isinstance(raw_args, str):
                try:
                    parsed = json.loads(raw_args) if raw_args.strip() else {}
                except ValueError as exc:
                    raise FormatError(
                        message=f"工具 '{fn['name']}' 的参数不是合法 JSON 字符串: {exc}",
                        extra={"raw_arguments": raw_args},
                    )
                if not isinstance(parsed, dict):
                    raise FormatError(
                        message=f"工具 '{fn['name']}' 的参数必须为 JSON 对象（dict）。",
                        extra={"raw_arguments": raw_args},
                    )
            elif not isinstance(raw_args, dict):
                raise FormatError(
                    message=f"工具 '{fn['name']}' 的参数类型不合法，期望 JSON 对象。",
                    extra={"raw_arguments": str(raw_args)},
                )
        return message

    def query(
        self,
        messages: list[dict[str, Any]],
        tools: list[dict] = LOCAL_DESK_TOOLS,
    ) -> dict[str, Any]:
        """向本地模型发送 messages + tools，返回经契约校验的 assistant message 并记录 Token/TTFT 埋点。"""
        started_at = time.perf_counter()
        if self.mock_handler:
            msg = self.mock_handler(messages, tools)
            elapsed_ms = round((time.perf_counter() - started_at) * 1000.0, 2)
            raw_usage = msg.get("usage") if isinstance(msg, dict) else None
            self.last_call_telemetry = {
                "latency_ms": elapsed_ms,
                "ttft_ms": elapsed_ms,
                "prompt_tokens": int(raw_usage.get("prompt_tokens", 0)) if isinstance(raw_usage, dict) else 0,
                "completion_tokens": int(raw_usage.get("completion_tokens", 0)) if isinstance(raw_usage, dict) else 0,
                "total_tokens": int(raw_usage.get("total_tokens", 0)) if isinstance(raw_usage, dict) else 0,
            }
            return self._validate_tool_calls(msg)

        payload = {
            "model": self.model_name,
            "messages": messages,
            "tools": tools,
            "temperature": 0.1,
            "stream": self.stream,
        }

        last_err: Exception | None = None
        for attempt in range(self.max_retries + 1):
            attempt_start = time.perf_counter()
            try:
                resp = requests.post(
                    self.api_url,
                    headers=self._headers(),
                    json=payload,
                    timeout=self.timeout,
                    stream=self.stream,
                )
                if resp.status_code >= 500:
                    raise requests.HTTPError(
                        f"Upstream 5xx error: HTTP {resp.status_code}", response=resp
                    )
                resp.raise_for_status()

                if self.stream:
                    message, ttft_ms, usage = self._parse_stream_response(resp, attempt_start)
                    total_ms = round((time.perf_counter() - attempt_start) * 1000.0, 2)
                else:
                    res_json = resp.json()
                    total_ms = round((time.perf_counter() - attempt_start) * 1000.0, 2)
                    ttft_ms = total_ms
                    message = res_json["choices"][0]["message"]
                    u = res_json.get("usage") or {}
                    usage = {
                        "prompt_tokens": int(u.get("prompt_tokens", 0)),
                        "completion_tokens": int(u.get("completion_tokens", 0)),
                        "total_tokens": int(u.get("total_tokens", 0)),
                    }

                self.last_call_telemetry = {
                    "latency_ms": total_ms,
                    "ttft_ms": ttft_ms if ttft_ms is not None else total_ms,
                    "prompt_tokens": usage.get("prompt_tokens", 0),
                    "completion_tokens": usage.get("completion_tokens", 0),
                    "total_tokens": usage.get("total_tokens", 0),
                }
                return self._validate_tool_calls(message)

            except FormatError:
                raise
            except (requests.Timeout, requests.ConnectionError, requests.HTTPError) as exc:
                # 4xx 客户端错误不重试，立即抛出
                if isinstance(exc, requests.HTTPError) and exc.response is not None and 400 <= exc.response.status_code < 500:
                    raise RuntimeError(f"调用本地模型失败 (HTTP {exc.response.status_code}): {exc}") from exc
                last_err = exc
                if attempt < self.max_retries:
                    time.sleep(self.retry_backoff * (2**attempt))
                    continue
                raise RuntimeError(
                    f"调用本地模型失败（已重试 {self.max_retries} 次）: {last_err}"
                ) from exc
            except Exception as exc:
                raise RuntimeError(f"调用本地模型异常: {exc}") from exc

        raise RuntimeError(f"调用本地模型失败: {last_err}")
