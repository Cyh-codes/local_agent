"""
file_tools.py - 确定性磁盘 I/O 与安全文件工具集

核心工程改进：
1. 8KB 分块流式 SHA-256 查重，大文件恒定低内存占用。
2. 跨盘符移动兼容：统一使用 shutil.move 替代 Path.rename，规避 Windows [WinError 17]。
3. 控制反转（IoC）解耦 input()：preview_and_clean_duplicates 支持 dry_run 与 confirm_callback，
   彻底适配 Streamlit UI 与自动化测试，零终端阻塞。
4. 全部文件操作均经过 sandbox.validate_safe_path 强校验。
"""

import hashlib
import shutil
from datetime import datetime
from pathlib import Path
from typing import Callable

from send2trash import send2trash

from sandbox import PROTECTED_DIRS, SandboxError, validate_safe_path
from undo_manager import DEFAULT_LOG_PATH, UndoManager, record_transaction


def scan_directory(
    folder_path: str,
    extension: str = "",
    sandbox_root: str | Path | None = None,
) -> list[dict]:
    """递归扫描沙箱内指定目录的文件元数据（自动跳过受保护资产目录）。"""
    target_dir = validate_safe_path(folder_path, sandbox_root=sandbox_root)
    if not target_dir.exists() or not target_dir.is_dir():
        return []

    target_ext = extension.strip().lower()
    if target_ext and not target_ext.startswith("."):
        target_ext = f".{target_ext}"

    protected_lower = {d.lower() for d in PROTECTED_DIRS}
    file_list = []

    for item in target_dir.rglob("*"):
        try:
            rel_parts = item.relative_to(target_dir).parts
        except ValueError:
            continue
        if any(part.lower() in protected_lower for part in rel_parts):
            continue

        if item.is_file():
            if target_ext and item.suffix.lower() != target_ext:
                continue
            file_list.append(
                {
                    "name": item.name,
                    "path": str(item.resolve()),
                    "size_bytes": item.stat().st_size,
                    "extension": item.suffix.lower(),
                }
            )

    return file_list


def calculate_sha256(file_path: str | Path, chunk_size: int = 8192) -> str:
    """8KB 分块流式计算文件 SHA-256 指纹，杜绝大文件 OOM。"""
    hasher = hashlib.sha256()
    try:
        with open(file_path, "rb") as f:
            while True:
                chunk = f.read(chunk_size)
                if not chunk:
                    break
                hasher.update(chunk)
        return hasher.hexdigest()
    except (PermissionError, FileNotFoundError):
        return ""


def find_duplicate_files(
    folder_path: str,
    sandbox_root: str | Path | None = None,
) -> dict[str, list[str]]:
    """基于 8KB 流式 SHA-256 指纹识别重复文件（先按字节大小分组跳过唯一大小文件以进一步提速）。"""
    all_files = scan_directory(folder_path, sandbox_root=sandbox_root)

    size_groups: dict[int, list[str]] = {}
    for f in all_files:
        if f["size_bytes"] == 0:
            continue
        size_groups.setdefault(f["size_bytes"], []).append(f["path"])

    fingerprint_map: dict[str, list[str]] = {}
    for paths in size_groups.values():
        if len(paths) < 2:
            continue
        for file_path in sorted(paths):
            fp = calculate_sha256(file_path)
            if fp:
                fingerprint_map.setdefault(fp, []).append(file_path)

    return {fp: paths for fp, paths in fingerprint_map.items() if len(paths) > 1}


def safe_delete_file(
    file_path: str | Path,
    sandbox_root: str | Path | None = None,
) -> bool:
    """通过沙箱校验后将文件安全移入系统回收站（非硬删除）。"""
    safe_path = validate_safe_path(file_path, sandbox_root=sandbox_root, allow_nonexistent=False)
    try:
        send2trash(str(safe_path))
        return True
    except Exception:
        return False


def plan_duplicate_cleanup(duplicates: dict[str, list[str]]) -> tuple[list[str], list[str]]:
    """生成重复文件清理计划：每组默认保留按路径排序的第 1 个作为原件，其余标为待清理副本。"""
    to_keep: list[str] = []
    to_delete: list[str] = []
    for paths in duplicates.values():
        ordered = sorted(paths)
        if not ordered:
            continue
        to_keep.append(ordered[0])
        to_delete.extend(ordered[1:])
    return to_keep, to_delete


def preview_and_clean_duplicates(
    duplicates: dict[str, list[str]],
    *,
    dry_run: bool = False,
    confirm_callback: Callable[[list[str], list[str]], bool] | None = None,
    sandbox_root: str | Path | None = None,
) -> int:
    """
    展示重复文件清理预览并按控制反转（IoC）策略执行安全清理。

    - dry_run=True：仅返回预览不触发任何交互与删除（返回 0）。
    - confirm_callback：由上层 CLI / Streamlit UI / 单元测试注入确认逻辑，彻底解耦 input()。
    - 两者皆未提供时，才退回到交互式终端 input() 确认（兼容旧 CLI）。
    """
    if not duplicates:
        return 0

    to_keep, to_delete = plan_duplicate_cleanup(duplicates)
    if dry_run:
        return 0

    if confirm_callback is not None:
        approved = bool(confirm_callback(to_keep, to_delete))
    else:
        print("\n" + "=" * 50)
        print("[Diff Preview] 重复文件清理规划")
        print(f"保留原件 ({len(to_keep)}): {to_keep}")
        print(f"待移入回收站副本 ({len(to_delete)}): {to_delete}")
        approved = input("\n[注意] 核对预览，是否确认移入回收站? (y/n): ").strip().lower() == "y"

    if not approved:
        return 0

    success_count = 0
    for dup_path in to_delete:
        if safe_delete_file(dup_path, sandbox_root=sandbox_root):
            success_count += 1
    return success_count


def read_file_content(
    file_path: str,
    chunk_index: int = 1,
    chunk_size: int = 1500,
    keyword: str = "",
    sandbox_root: str | Path | None = None,
) -> tuple[str, dict]:
    """安全分页/关键词阅读文本文件（UTF-8 -> GBK 编码降级）。"""
    clean_path = validate_safe_path(file_path, sandbox_root=sandbox_root)
    if not clean_path.is_file():
        return f"[错误] 文件不存在或不是有效文件: {file_path}", {}

    try:
        content = clean_path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        content = clean_path.read_text(encoding="gbk", errors="replace")

    lines = content.splitlines(keepends=True)
    total_chars = len(content)

    if keyword and keyword.strip():
        matched_lines = [
            f"L{idx + 1}: {line.strip()}"
            for idx, line in enumerate(lines)
            if keyword.lower() in line.lower()
        ]
        return (
            "\n".join(matched_lines) if matched_lines else f"未检索到匹配关键词 '{keyword}' 的内容",
            {
                "mode": "grep",
                "keyword": keyword,
                "matched_lines": len(matched_lines),
                "total_lines": len(lines),
            },
        )

    chunk_size = max(100, chunk_size)
    total_chunks = max(1, (total_chars + chunk_size - 1) // chunk_size)
    chunk_index = max(1, min(chunk_index, total_chunks))
    start_pos = (chunk_index - 1) * chunk_size
    end_pos = min(start_pos + chunk_size, total_chars)
    return content[start_pos:end_pos], {
        "mode": "chunk",
        "current_chunk": chunk_index,
        "total_chunks": total_chunks,
        "total_chars": total_chars,
        "has_more": chunk_index < total_chunks,
    }


def safe_rename_file(
    src_path: str,
    dst_path: str,
    *,
    sandbox_root: str | Path | None = None,
    log_path: Path = DEFAULT_LOG_PATH,
    batch_id: str = "",
) -> tuple[bool, str]:
    """双向沙箱校验 + 跨盘符 shutil.move 安全重命名/移动 + 事务落盘。"""
    try:
        src = validate_safe_path(src_path, sandbox_root=sandbox_root, allow_nonexistent=False)
        dst = validate_safe_path(dst_path, sandbox_root=sandbox_root, allow_nonexistent=True)
    except SandboxError as se:
        return False, str(se)
    except FileNotFoundError as fe:
        return False, str(fe)

    if dst.exists():
        return False, f"目标路径已存在同名文件: {dst_path}，已取消操作防止覆写"

    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        # 使用 shutil.move 兼容 Windows 跨盘符移动（规避 Path.rename 的 [WinError 17]）
        shutil.move(str(src), str(dst))
        record_transaction(
            action_type="rename",
            src_path=str(src),
            dst_path=str(dst),
            log_path=log_path,
            batch_id=batch_id,
        )
        return True, f"成功将 {src.name} 移动/重命名为 {dst.name}（事务已记录，可随时回滚）"
    except Exception as exc:
        return False, f"重命名/移动异常: {exc}"


def normalize_path(path_str: str) -> Path:
    """净化常见桌面路径引号并解析绝对路径。"""
    cleaned = str(path_str).strip().strip("'\"").strip()
    return Path(cleaned).resolve()


def create_file_snapshot(file_path: Path) -> str:
    """覆盖写入前生成快照备份，存放于 .localdesk_backup 目录。"""
    backup_dir = file_path.parent / ".localdesk_backup"
    backup_dir.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    backup_file = backup_dir / f"{file_path.stem}_{timestamp}{file_path.suffix}"
    shutil.copy2(str(file_path), str(backup_file))
    return str(backup_file)


def write_file_content(
    file_path: str,
    content: str,
    mode: str = "write",
    *,
    sandbox_root: str | Path | None = None,
    log_path: Path = DEFAULT_LOG_PATH,
    batch_id: str = "",
) -> tuple[bool, str]:
    """沙箱校验 + 覆盖前快照 + 事务落盘写入文件。"""
    clean_path = validate_safe_path(file_path, sandbox_root=sandbox_root, allow_nonexistent=True)
    clean_path.parent.mkdir(parents=True, exist_ok=True)

    file_existed = clean_path.exists()
    backup_file = create_file_snapshot(clean_path) if file_existed else ""

    with open(clean_path, "w", encoding="utf-8") as f:
        f.write(content)

    if file_existed:
        record_transaction("write_overwrite", str(clean_path), backup_file, log_path=log_path, batch_id=batch_id)
    else:
        record_transaction("create_file", str(clean_path), "", log_path=log_path, batch_id=batch_id)

    return True, f"成功写入文件: {clean_path.name} (大小: {len(content)} 字符)"


def batch_rename_files(
    mappings: list[dict[str, str]],
    *,
    sandbox_root: str | Path | None = None,
    log_path: Path = DEFAULT_LOG_PATH,
) -> tuple[bool, str, int]:
    """
    两阶段预检（All-or-Nothing）+ 跨盘符 shutil.move + 同批次 batch_id 原子记账。
    任一源缺失、沙箱违规或目标碰撞即 0 变更中止。
    """
    if not mappings:
        return False, "映射列表不能为空", 0

    resolved_pairs: list[tuple[Path, Path]] = []
    seen_dsts: set[Path] = set()

    # Phase 1: 严格全量预检（沙箱 + 存在性 + 磁盘冲突 + 批内目标撞车）
    for m in mappings:
        src_str = m.get("src", "")
        dst_str = m.get("dst", "")
        if not src_str or not dst_str:
            return False, "映射项必须包含 'src' 和 'dst'", 0

        src = validate_safe_path(src_str, sandbox_root=sandbox_root, allow_nonexistent=False)
        dst = validate_safe_path(dst_str, sandbox_root=sandbox_root, allow_nonexistent=True)
        if dst.exists():
            return False, f"目标文件已存在，预检中止（0 变更）: {dst.name}", 0
        if dst in seen_dsts:
            return False, f"批次内存在重复目标路径，预检中止（0 变更）: {dst.name}", 0
        seen_dsts.add(dst)
        resolved_pairs.append((src, dst))

    # Phase 2: 统一分配 batch_id 执行跨盘符安全移动并记账
    mgr = UndoManager(log_path=log_path)
    batch_id = mgr.create_batch_id()
    for src, dst in resolved_pairs:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dst))
        mgr.record_action(batch_id=batch_id, action_type="rename", src=str(src), dst=str(dst))

    return True, f"成功批量重命名 {len(resolved_pairs)} 个文件（批次ID: {batch_id}）", len(resolved_pairs)
