"""
environment.py - 本地可信执行环境（Sandbox + Tool Registry + Head-Tail Guard + Batch Undo）

核心职责：
1. 工具注册表（TOOL_REGISTRY）动态分发，主循环零 if/elif 耦合（开闭原则 OCP）。
2. 全量工具强制过沙箱安检门（sandbox.validate_safe_path / obsidian_tools.validate_vault_path）。
3. Head-Tail 6000 字符硬截断守卫，防止大文件撑爆端侧 7B 上下文窗口。
4. 统一通过 UndoManager 维护 batch_id 批次原子事务，全部移动走 shutil.move 兼容跨盘符。
5. 显式回传 mutated 物理变更标记，为上层 VerificationGate 提供不可伪造的 Ground Truth。
"""

import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

from exceptions import Submitted
from file_tools import (
    create_file_snapshot,
    find_duplicate_files,
    plan_duplicate_cleanup,
    preview_and_clean_duplicates,
)
from git_tools import aggregate_git_evidence, get_git_log_numstat
from obsidian_tools import sync_daily_til_to_vault
from sandbox import PROTECTED_DIRS, SandboxError, validate_safe_path
from undo_manager import UndoManager


class LocalDeskEnvironment:
    def __init__(
        self,
        root_dir: str | Path = ".",
        max_output_chars: int = 6000,
        undo_log_path: str | Path | None = None,
        confirm_callback: Callable[[list[str], list[str]], bool] | None = None,
        vault_root: str | Path | None = None,
    ):
        self.root_dir = Path(root_dir).resolve()
        self.max_output_chars = max_output_chars
        self.undo_mgr = UndoManager(
            log_path=Path(undo_log_path) if undo_log_path else (self.root_dir / ".undo_log.json")
        )
        self.confirm_callback = confirm_callback
        self.vault_root = Path(vault_root).resolve() if vault_root else None

        self.TOOL_REGISTRY: dict[str, Callable[..., Any]] = {
            "scan_directory": self._tool_scan_directory,
            "read_file": self._tool_read_file,
            "write_file": self._tool_write_file,
            "rename_file": self._tool_rename_file,
            "batch_rename": self._tool_batch_rename,
            "find_duplicates": self._tool_find_duplicates,
            "clean_duplicates": self._tool_clean_duplicates,
            "undo": self._tool_undo,
            "sync_obsidian": self._tool_sync_obsidian,
            "generate_git_report": self._tool_generate_git_report,
            "finish": self._tool_finish,
        }

    def execute(self, tool_call_fn: dict[str, Any]) -> dict[str, Any]:
        """
        统一执行入口：接收 {"name": "...", "arguments": "..."}
        返回标准化 Observation 字典：
        {"output": str, "returncode": int, "exception_info": str, "mutated": bool, "mutation_desc": str}
        """
        fn_name = tool_call_fn.get("name")
        raw_args = tool_call_fn.get("arguments", {})

        try:
            args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args or {})
        except Exception as exc:
            return {
                "output": "",
                "returncode": 1,
                "exception_info": f"参数 JSON 解析失败: {exc}",
                "mutated": False,
                "mutation_desc": "",
            }

        if fn_name not in self.TOOL_REGISTRY:
            return {
                "output": "",
                "returncode": 1,
                "exception_info": f"未知工具: '{fn_name}'。当前支持的工具: {list(self.TOOL_REGISTRY.keys())}",
                "mutated": False,
                "mutation_desc": "",
            }

        try:
            raw_res = self.TOOL_REGISTRY[fn_name](**args)
            if isinstance(raw_res, tuple) and len(raw_res) == 3:
                result_str, mutated, mutation_desc = raw_res
            else:
                result_str, mutated, mutation_desc = str(raw_res), False, ""

            safe_output = self._truncate_output(result_str)
            return {
                "output": safe_output,
                "returncode": 0,
                "exception_info": "",
                "mutated": bool(mutated),
                "mutation_desc": str(mutation_desc),
            }
        except Submitted:
            raise
        except SandboxError as se:
            return {
                "output": "",
                "returncode": 1,
                "exception_info": f"[安全红线拦截 - {type(se).__name__}]: {se}",
                "mutated": False,
                "mutation_desc": "",
            }
        except FileNotFoundError as fe:
            return {
                "output": "",
                "returncode": 1,
                "exception_info": f"[路径不存在 - FileNotFoundError]: {fe}",
                "mutated": False,
                "mutation_desc": "",
            }
        except TypeError as te:
            return {
                "output": "",
                "returncode": 1,
                "exception_info": f"[参数契约错误 - TypeError]: 调用 '{fn_name}' 参数不匹配: {te}",
                "mutated": False,
                "mutation_desc": "",
            }
        except Exception as exc:
            return {
                "output": "",
                "returncode": 1,
                "exception_info": f"执行工具 '{fn_name}' 异常: {type(exc).__name__} - {exc}",
                "mutated": False,
                "mutation_desc": "",
            }

    def _truncate_output(self, text: str) -> str:
        """Head-Tail 6000 字符硬截断守卫：保留首尾并折叠中间冗余内容，防端侧 7B 上下文溢出。"""
        if len(text) <= self.max_output_chars:
            return text

        half = self.max_output_chars // 2
        elided = len(text) - self.max_output_chars
        return (
            f"{text[:half]}\n\n"
            f"<warning>\n"
            f"⚠️ [系统截断]: 输出过长（共 {len(text)} 字符），已折叠中间 {elided} 个字符！\n"
            f"请勿反复全量读取！若需查看后续内容，请调用 read_file 指定 line_start/line_count 或 keyword 精准检索。\n"
            f"</warning>\n\n"
            f"{text[-half:]}"
        )

    # --- 全量沙箱保护工具实现 ---

    def _tool_scan_directory(self, target_path: str = ".", filter_ext: str = "") -> str:
        safe_dir = validate_safe_path(target_path, sandbox_root=self.root_dir, allow_nonexistent=False)
        if not safe_dir.is_dir():
            return f"错误: 目标路径不是一个目录: {target_path}"

        ext = filter_ext.strip().lower()
        if ext and not ext.startswith("."):
            ext = f".{ext}"

        protected_lower = {d.lower() for d in PROTECTED_DIRS}
        items = []
        for item in sorted(safe_dir.iterdir(), key=lambda x: (not x.is_dir(), x.name.lower())):
            if item.name.lower() in protected_lower:
                continue
            if ext and (item.is_dir() or item.suffix.lower() != ext):
                continue
            tag = "[DIR]" if item.is_dir() else "[FILE]"
            size_str = f" ({item.stat().st_size} bytes)" if item.is_file() else ""
            items.append(f"{tag} {item.name}{size_str}")

        return f"扫描成功，目录 '{safe_dir.name}' 共计 {len(items)} 项:\n" + "\n".join(items[:80])

    def _tool_read_file(
        self,
        target_path: str,
        line_start: int = 1,
        line_count: int = 60,
        keyword: str = "",
    ) -> str:
        safe_file = validate_safe_path(target_path, sandbox_root=self.root_dir, allow_nonexistent=False)
        if not safe_file.is_file():
            return f"错误: 文件不存在或不是普通文件: {target_path}"

        try:
            text = safe_file.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            text = safe_file.read_text(encoding="gbk", errors="replace")

        lines = text.splitlines()
        total_lines = len(lines)

        if keyword and keyword.strip():
            matched = [
                f"{idx + 1:4d} | {line}"
                for idx, line in enumerate(lines)
                if keyword.lower() in line.lower()
            ]
            if not matched:
                return f"=== 文件: {safe_file.name} (共 {total_lines} 行) ===\n未检索到关键词 '{keyword}'"
            return (
                f"=== 文件: {safe_file.name} 关键词 '{keyword}' 命中 {len(matched)} 行 / 共 {total_lines} 行 ===\n"
                + "\n".join(matched)
            )

        start_idx = max(0, int(line_start) - 1)
        count = max(1, int(line_count))
        selected = lines[start_idx : start_idx + count]
        numbered = [f"{i + start_idx + 1:4d} | {line}" for i, line in enumerate(selected)]
        end_line = start_idx + len(selected)
        header = f"=== 文件: {safe_file.name} (第 {start_idx + 1}~{end_line} 行 / 共 {total_lines} 行) ===\n"
        return header + "\n".join(numbered)

    def _tool_write_file(self, target_path: str, file_content: str) -> tuple[str, bool, str]:
        safe_target = validate_safe_path(target_path, sandbox_root=self.root_dir, allow_nonexistent=True)
        safe_target.parent.mkdir(parents=True, exist_ok=True)

        existed = safe_target.exists()
        backup_file = create_file_snapshot(safe_target) if existed else ""
        safe_target.write_text(file_content, encoding="utf-8")

        batch_id = self.undo_mgr.create_batch_id()
        if existed:
            self.undo_mgr.record_action(
                batch_id=batch_id,
                action_type="write_overwrite",
                src=str(safe_target),
                dst=backup_file,
            )
            action_desc = f"覆盖写入 {safe_target.name}"
        else:
            self.undo_mgr.record_action(
                batch_id=batch_id,
                action_type="create_file",
                src=str(safe_target),
                dst="",
            )
            action_desc = f"新建文件 {safe_target.name}"

        return (
            f"成功写入文件: {safe_target.name}（{len(file_content)} 字符，批次ID: {batch_id}）",
            True,
            action_desc,
        )

    def _tool_rename_file(self, target_path: str, dst_path: str) -> tuple[str, bool, str]:
        src = validate_safe_path(target_path, sandbox_root=self.root_dir, allow_nonexistent=False)
        dst = validate_safe_path(dst_path, sandbox_root=self.root_dir, allow_nonexistent=True)

        if dst.exists():
            return f"冲突中止: 目标路径已存在同名文件 {dst.name}", False, ""

        batch_id = self.undo_mgr.create_batch_id()
        dst.parent.mkdir(parents=True, exist_ok=True)
        # 统一使用 shutil.move 兼容 Windows 跨盘符移动
        shutil.move(str(src), str(dst))
        self.undo_mgr.record_action(batch_id=batch_id, action_type="rename", src=str(src), dst=str(dst))

        return (
            f"重命名成功（批次ID: {batch_id}）: {src.name} -> {dst.name}",
            True,
            f"重命名 {src.name} -> {dst.name}",
        )

    def _tool_batch_rename(self, rename_mappings: list[dict[str, str]]) -> tuple[str, bool, str]:
        """两阶段预检（All-or-Nothing）+ 沙箱强校验 + shutil.move + 同批次 batch_id 原子保护。"""
        if not rename_mappings:
            return "错误: rename_mappings 不能为空", False, ""

        # Phase 1: 全量预检，任一项越界/缺失/撞名则 0 变更中止
        resolved_pairs: list[tuple[Path, Path]] = []
        seen_dsts: set[Path] = set()
        for item in rename_mappings:
            src_raw = item.get("src", "")
            dst_raw = item.get("dst", "")
            if not src_raw or not dst_raw:
                return "预检失败（0 变更）: 每项必须包含 'src' 和 'dst'", False, ""

            src = validate_safe_path(src_raw, sandbox_root=self.root_dir, allow_nonexistent=False)
            dst = validate_safe_path(dst_raw, sandbox_root=self.root_dir, allow_nonexistent=True)
            if dst.exists():
                return f"预检冲突中止（0 变更）: 目标位置已存在同名文件 {dst.name}", False, ""
            if dst in seen_dsts:
                return f"预检冲突中止（0 变更）: 批次内存在重复目标 {dst.name}", False, ""
            seen_dsts.add(dst)
            resolved_pairs.append((src, dst))

        # Phase 2: 统一 batch_id 原子执行跨盘符移动与记账
        batch_id = self.undo_mgr.create_batch_id()
        logs = []
        for src, dst in resolved_pairs:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(src), str(dst))
            self.undo_mgr.record_action(batch_id=batch_id, action_type="rename", src=str(src), dst=str(dst))
            logs.append(f"成功: {src.name} -> {dst.name}")

        return (
            f"批量重命名完成（批次ID: {batch_id}），成功 {len(resolved_pairs)}/{len(rename_mappings)} 项:\n"
            + "\n".join(logs),
            True,
            f"批量重命名 {len(resolved_pairs)} 个文件 ({batch_id})",
        )

    def _tool_find_duplicates(self, target_path: str = ".") -> str:
        dups = find_duplicate_files(target_path, sandbox_root=self.root_dir)
        if not dups:
            return f"查重完成: 目录 '{target_path}' 未发现内容重复的文件。"

        lines = [f"查重完成: 共发现 {len(dups)} 组内容完全相同的重复文件:"]
        for fp, paths in dups.items():
            rel_names = [str(Path(p).relative_to(self.root_dir)) for p in paths]
            lines.append(f"- SHA256[{fp[:12]}...]: {rel_names}")
        return "\n".join(lines)

    def _tool_clean_duplicates(self, target_path: str = ".", dry_run: bool = True) -> tuple[str, bool, str]:
        """与终端 input() 完全解耦：dry_run=True 仅输出规划；dry_run=False 需经 confirm_callback 批准。"""
        dups = find_duplicate_files(target_path, sandbox_root=self.root_dir)
        if not dups:
            return f"目录 '{target_path}' 无重复文件，无需清理。", False, ""

        to_keep, to_delete = plan_duplicate_cleanup(dups)
        if dry_run:
            return (
                f"[Dry-Run 预览，未删除任何文件] 发现 {len(dups)} 组重复文件：\n"
                f"保留原件 ({len(to_keep)}): {[Path(p).name for p in to_keep]}\n"
                f"待移入回收站副本 ({len(to_delete)}): {[Path(p).name for p in to_delete]}",
                False,
                "",
            )

        if self.confirm_callback is None:
            return (
                "[安全拒绝] 当前处于非交互执行模式且未配置 confirm_callback，"
                "拒绝直接清理文件；请先使用 dry_run=true 预览或通过 UI/CLI 确认回调授权。",
                False,
                "",
            )

        removed = preview_and_clean_duplicates(
            dups,
            dry_run=False,
            confirm_callback=self.confirm_callback,
            sandbox_root=self.root_dir,
        )
        if removed > 0:
            return f"已按确认结果将 {removed} 个重复副本安全移入回收站。", True, f"清理 {removed} 个重复文件"
        return "用户取消清理或未移入任何文件（0 变更）。", False, ""

    def _tool_undo(self) -> tuple[str, bool, str]:
        ok, msg = self.undo_mgr.undo_last_batch()
        return msg, ok, "执行批次 Undo 回滚" if ok else ""

    def _tool_sync_obsidian(self, note_content: str, date_str: str = "") -> tuple[str, bool, str]:
        ok, msg = sync_daily_til_to_vault(
            content=note_content,
            date_str=date_str or None,
            vault_root=self.vault_root,
        )
        return msg, ok, "同步笔记至 Obsidian Vault" if ok else ""

    def _tool_generate_git_report(self, target_path: str = ".", since: str = "today") -> str:
        safe_repo = validate_safe_path(target_path, sandbox_root=self.root_dir, allow_nonexistent=False)
        commits = get_git_log_numstat(repo_path=str(safe_repo), since=since)
        if not commits and since:
            commits = get_git_log_numstat(repo_path=str(safe_repo), since="", max_count=5)
        if not commits:
            return f"目录 '{safe_repo.name}' 未检测到可用 Git 提交记录。"

        evidence = aggregate_git_evidence(commits)
        today = datetime.now().strftime("%Y-%m-%d")
        top_files = "\n".join(
            f"- `{f['file']}`（变动 {f['changes']} 行）" for f in evidence["top_modified_files"][:5]
        )
        commit_lines = "\n".join(
            f"- `{c['short_hash']}` (+{c['added']}/-{c['deleted']}) {c['message']}"
            for c in evidence["commit_summaries"][:10]
        )
        return (
            f"# Git 研发证据链摘要 ({today})\n"
            f"- 提交数：{evidence['total_commits']} | 影响文件：{evidence['total_files_changed']} | "
            f"代码变动：+{evidence['total_lines_added']} / -{evidence['total_lines_deleted']}（净增 {evidence['net_lines_change']:+}）\n"
            f"## 近期提交\n{commit_lines}\n"
            f"## 核心变更文件\n{top_files}"
        )

    def _tool_finish(self, final_answer: str) -> str:
        raise Submitted(final_answer)
