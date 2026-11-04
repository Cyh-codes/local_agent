"""
environment.py - 本地可信执行环境
集成工具注册表 (TOOL_REGISTRY)、头尾截断守卫 (Head-Tail Guard) 与沙箱检查
"""

import json
from pathlib import Path
from typing import Any
from undo_manager import UndoManager
from exceptions import Submitted


class LocalDeskEnvironment:
    def __init__(self, root_dir: str = ".", max_output_chars: int = 6000):
        self.root_dir = Path(root_dir).resolve()
        self.max_output_chars = max_output_chars
        self.undo_mgr = UndoManager()

        # 核心：工具注册表，主循环一行工具名不写，全部动态分发 (对标 OCP 开闭原则)
        self.TOOL_REGISTRY = {
            "scan_directory": self._tool_scan_directory,
            "read_file": self._tool_read_file,
            "batch_rename": self._tool_batch_rename,
            "finish": self._tool_finish,
        }

    def execute(self, tool_call_fn: dict) -> dict[str, Any]:
        """
        统一执行入口：接收 {"name": "...", "arguments": "..."}
        返回标准化 Observation 字典：{"output": str, "returncode": int, "exception_info": str}
        """
        fn_name = tool_call_fn.get("name")
        raw_args = tool_call_fn.get("arguments", {})

        args = json.loads(raw_args) if isinstance(raw_args, str) else raw_args

        # 1. 检查工具是否在注册表中
        if fn_name not in self.TOOL_REGISTRY:
            return {
                "output": "",
                "returncode": 1,
                "exception_info": f"未知工具: '{fn_name}'。当前支持的工具: {list(self.TOOL_REGISTRY.keys())}"
            }

        # 2. 动态分发执行
        try:
            result_str = self.TOOL_REGISTRY[fn_name](**args)
            safe_output = self._truncate_output(result_str)
            return {"output": safe_output, "returncode": 0, "exception_info": ""}
        except Submitted:
            # 正常提交信号直接向上冒泡给 Agent 控制层退出
            raise
        except Exception as e:
            return {"output": "", "returncode": 1, "exception_info": f"执行工具 '{fn_name}' 异常: {type(e).__name__} - {e}"}

    def _truncate_output(self, text: str) -> str:
        """
        头尾硬截断守卫：超过字符阈值折叠中间内容，注入 warning 引导模型按行针对性阅读
        防止端侧 7B 窗口被大文件吃爆而陷入自回归复读死循环
        """
        if len(text) <= self.max_output_chars:
            return text

        half = self.max_output_chars // 2
        elided = len(text) - self.max_output_chars
        return (
            f"{text[:half]}\n\n"
            f"<warning>\n"
            f"⚠️ [系统截断]: 命令输出过长（共 {len(text)} 字符），已折叠中间 {elided} 个字符！\n"
            f"请勿反复全量读取！若需查看后续内容，请调用 read_file 并指定 line_start 与 line_count 针对性翻页。\n"
            f"</warning>\n\n"
            f"{text[-half:]}"
        )

    # --- 具体工具业务实现 ---

    def _tool_scan_directory(self, target_path: str = ".", filter_ext: str = "") -> str:
        """扫描指定目录下的文件和文件夹元数据"""
        raw_p = Path(target_path)
        p = raw_p if raw_p.is_absolute() else (self.root_dir / raw_p).resolve()

        if not p.exists():
            return f"错误: 目标路径不存在: {target_path}"
        if not p.is_dir():
            return f"错误: 目标路径不是一个目录: {target_path}"

        items = []
        for item in p.iterdir():
            if not filter_ext or item.name.endswith(filter_ext):
                tag = "[DIR]" if item.is_dir() else "[FILE]"
                size_str = f" ({item.stat().st_size} bytes)" if item.is_file() else ""
                items.append(f"{tag} {item.name}{size_str}")

        return f"扫描成功，目录 '{p.name}' 共计 {len(items)} 项:\n" + "\n".join(items[:60])

    def _tool_read_file(self, target_path: str, line_start: int = 1, line_count: int = 60) -> str:
        """安全读取文本文件内容，支持按行切片"""
        raw_p = Path(target_path)
        p = raw_p if raw_p.is_absolute() else (self.root_dir / raw_p).resolve()

        if not p.is_file():
            return f"错误: 文件不存在或不是普通文件: {target_path}"

        lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
        total_lines = len(lines)
        start_idx = max(0, line_start - 1)
        selected = lines[start_idx : start_idx + line_count]

        numbered = [f"{i + start_idx + 1:4d} | {line}" for i, line in enumerate(selected)]
        header = f"=== 文件: {p.name} (第 {start_idx+1}~{start_idx+len(selected)} 行 / 共 {total_lines} 行) ===\n"
        return header + "\n".join(numbered)

    def _tool_batch_rename(self, rename_mappings: list[dict[str, str]]) -> str:
        """
        单步批量重命名，统一挂载 UndoManager 的 batch_id 事务保护
        """
        batch_id = self.undo_mgr.create_batch_id()
        success_count = 0
        logs = []

        for item in rename_mappings:
            raw_src = Path(item["src"])
            raw_dst = Path(item["dst"])
            src = raw_src if raw_src.is_absolute() else (self.root_dir / raw_src).resolve()
            dst = raw_dst if raw_dst.is_absolute() else (self.root_dir / raw_dst).resolve()

            if not src.exists():
                logs.append(f"跳过: 源文件不存在 {src.name}")
                continue
            if dst.exists():
                logs.append(f"冲突跳过: 目标位置已有同名文件 {dst.name}")
                continue

            # 预写日志记账后物理移动
            self.undo_mgr.record_action(batch_id=batch_id, action_type="rename", src=str(src), dst=str(dst))
            dst.parent.mkdir(parents=True, exist_ok=True)
            src.rename(dst)
            success_count += 1
            logs.append(f"成功: {src.name} -> {dst.name}")

        return f"批量重命名完成 (批次ID: {batch_id})，成功 {success_count}/{len(rename_mappings)} 项:\n" + "\n".join(logs)

    def _tool_finish(self, final_answer: str) -> str:
        """
        直接抛出 Submitted 异常，冒泡给控制层结束循环并交割结果
        """
        raise Submitted(final_answer)

