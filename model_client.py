"""
model_client.py - 本地 7B 模型通信适配层
支持独立 Tool Schema 定义与原生 tool_calls 解析
"""

import json
from typing import Any, Callable, Optional
import requests
from exceptions import FormatError

# 1. 精简独立的工具列表（参数天然隔离）
LOCAL_DESK_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "scan_directory",
            "description": "扫描指定目录下的文件和文件夹列表，支持后缀过滤",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_path": {"type": "string", "description": "目标目录路径，默认为当前目录 '.'"},
                    "filter_ext": {"type": "string", "description": "按文件后缀过滤，如 '.py' 或 '.md'，不限留空 ''"}
                },
                "required": ["target_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "安全读取文本文件内容，支持按行切片防上下文爆炸",
            "parameters": {
                "type": "object",
                "properties": {
                    "target_path": {"type": "string", "description": "要读取的目标文件路径"},
                    "line_start": {"type": "integer", "description": "起始行号（从 1 开始），默认 1"},
                    "line_count": {"type": "integer", "description": "读取行数（默认 60 行，切忌一次读取几千行）"}
                },
                "required": ["target_path"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "batch_rename",
            "description": "单步批量重命名或移动多个文件，自动由 Undo 批次事务日志保护",
            "parameters": {
                "type": "object",
                "properties": {
                    "rename_mappings": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "src": {"type": "string", "description": "源文件路径"},
                                "dst": {"type": "string", "description": "目标新路径"}
                            },
                            "required": ["src", "dst"]
                        },
                        "description": "重命名映射列表，如 [{'src': 'a.txt', 'dst': 'b.txt'}]"
                    }
                },
                "required": ["rename_mappings"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "finish",
            "description": "当且仅当用户交付的目标已全部达成时调用，向用户提交最终结果汇报",
            "parameters": {
                "type": "object",
                "properties": {
                    "final_answer": {"type": "string", "description": "向用户汇报的完整结果总结"}
                },
                "required": ["final_answer"]
            }
        }
    }
]


class LocalModel:
    def __init__(
        self,
        model_name: str = "qwen2.5-coder:7b",
        base_url: str = "http://localhost:11434",
        mock_handler: Optional[Callable[[list[dict[str, Any]], list[dict]], dict]] = None,
    ):
        self.model_name = model_name
        self.api_url = f"{base_url}/v1/chat/completions"
        self.mock_handler = mock_handler

    def query(self, messages: list[dict[str, Any]], tools: list[dict] = LOCAL_DESK_TOOLS) -> dict:
        """
        向 Ollama 发送标准 messages 列表，返回标准的 assistant message 字典
        """
        if self.mock_handler:
            return self.mock_handler(messages, tools)

        payload = {
            "model": self.model_name,
            "messages": messages,
            "tools": tools,
            "temperature": 0.1,
            "stream": False
        }
        try:
            resp = requests.post(self.api_url, json=payload, timeout=120)
            resp.raise_for_status()
            res_json = resp.json()
            message = res_json["choices"][0]["message"]
        except Exception as e:
            raise RuntimeError(f"调用本地模型失败: {e}")

        # 检查是否调用了工具
        tool_calls = message.get("tool_calls", [])
        if not tool_calls:
            # 7B 模型有时只输出文字闲聊而忘了调工具，抛出 FormatError 并附带范例
            raise FormatError(
                message="你的上一条回复没有调用任何工具！请通过 tool_calls 触发具体工具；若任务已完成请调用 finish 工具。",
                extra={"raw_content": message.get("content", "")}
            )

        return message
