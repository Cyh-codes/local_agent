"""
undo_manager.py - 基于 Saga 补偿思想的防御性事务账本与批次原子回滚引擎

核心特性：
1. batch_id 批次打包：单步批量改名/写入共用同一 batch_id，一键按 LIFO 逆序完整回滚。
2. 三道安全检查：栈非空校验 + 目标/快照存在校验 + 原路径同名碰撞防静默覆写 + 自动重建父目录。
3. 跨盘符兼容：底层统一使用 shutil.move 替代 Path.rename，根治 Windows [WinError 17]。
4. 全类型覆盖：支持 rename / move / create_file / write_overwrite 四类物理变更逆向还原。
"""

import json
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

DEFAULT_LOG_PATH = Path(".undo_log.json")


class TransactionRecord(BaseModel):
    """单次原子操作事务卡片，确保每次磁盘变更可追溯、可逆向补偿。"""

    tx_id: str = Field(
        default_factory=lambda: (
            datetime.now().strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:6]
        ),
        description="全局唯一流水号",
    )
    batch_id: str = Field(default="", description="批次号（同一批动作共享）")
    action_type: Literal["rename", "move", "create_file", "write_overwrite"] = Field(
        description="操作类型"
    )
    src_path: str = Field(description="原始文件路径或操作目标")
    dst_path: str = Field(default="", description="目标文件路径或备份快照文件路径")
    timestamp: str = Field(
        default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        description="记录生成时间",
    )
    status: Literal["committed", "rolled_back"] = Field(
        default="committed", description="事务状态"
    )


def _rollback_single_record(record: dict[str, Any]) -> tuple[bool, str]:
    """对单条 committed 事务执行三道安检 + 逆向物理补偿。"""
    action_type = record.get("action_type")
    src = Path(record.get("src_path", ""))
    dst = Path(record.get("dst_path", ""))

    if action_type in ("rename", "move"):
        # 安检 A：当前文件（原 dst）是否存在
        if not dst.exists():
            return False, f"❌ 撤销失败: 目标文件已不存在 {dst.name}"
        # 安检 B：原路径是否有同名碰撞（严防静默覆写用户新文件）
        if src.exists():
            return False, f"⚠️ 碰撞拦截: 原路径 {src.name} 已存在同名文件，拒绝覆写还原"
        # 安检 C：自动重建父目录 + shutil.move 兼容跨盘符移动
        try:
            src.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(dst), str(src))
            return True, f"✅ 已复原: {dst.name} -> {src.name}"
        except Exception as exc:
            return False, f"❌ 回滚物理执行异常: {exc}"

    if action_type == "create_file":
        if not src.exists():
            return False, f"❌ 撤销失败: 新建文件已不存在 {src.name}"
        try:
            src.unlink()
            return True, f"✅ 已删除新建文件: {src.name}"
        except Exception as exc:
            return False, f"❌ 删除新建文件异常: {exc}"

    if action_type == "write_overwrite":
        if not dst.exists():
            return False, f"❌ 撤销失败: 备份快照不存在 {dst.name}"
        try:
            src.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(dst), str(src))
            dst.unlink()
            return True, f"✅ 已从快照还原覆盖前内容: {src.name}"
        except Exception as exc:
            return False, f"❌ 快照还原异常: {exc}"

    return False, f"❌ 不支持的撤销动作类型: {action_type}"


class UndoManager:
    """支持 batch_id 批次原子回滚与三道安检的事务管理器（CLI 与 Streamlit 共用）。"""

    def __init__(self, log_path: Path | str = DEFAULT_LOG_PATH):
        self.log_path = Path(log_path)

    def _load_log(self) -> list[dict[str, Any]]:
        if not self.log_path.exists():
            return []
        try:
            return json.loads(self.log_path.read_text(encoding="utf-8"))
        except Exception:
            return []

    def _save_log(self, records: list[dict[str, Any]]) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_path.write_text(
            json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    def create_batch_id(self) -> str:
        """生成唯一批次号，将同一步中的多次物理文件变更作为一个原子批次打包。"""
        return f"batch_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:4]}"

    def record_action(
        self,
        batch_id: str,
        action_type: Literal["rename", "move", "create_file", "write_overwrite"],
        src: str,
        dst: str = "",
    ) -> TransactionRecord:
        """记录单次物理变更流水并持久化落盘。"""
        tx = TransactionRecord(
            batch_id=batch_id,
            action_type=action_type,
            src_path=str(src),
            dst_path=str(dst),
        )
        records = self._load_log()
        records.append(tx.model_dump())
        self._save_log(records)
        return tx

    def list_committed_batches(self) -> list[str]:
        """按时间顺序返回当前仍处于 committed 状态的批次 ID 列表（供 UI/CLI 展示）。"""
        seen: list[str] = []
        for r in self._load_log():
            if r.get("status") != "committed":
                continue
            bid = r.get("batch_id") or r.get("tx_id", "")
            if bid and bid not in seen:
                seen.append(bid)
        return seen

    def undo_last_batch(self) -> tuple[bool, str]:
        """按 LIFO 栈顺序回滚最近一个已提交批次，严格执行三道安检。"""
        records = self._load_log()

        # 安检 1：查找最近一条 committed 记录
        target_batch_id = None
        for r in reversed(records):
            if r.get("status") == "committed":
                target_batch_id = r.get("batch_id") or None
                break
        else:
            return False, "[撤销失败] 当前没有可撤销的磁盘操作"

        # 兼容无 batch_id 的历史单条记录
        if not target_batch_id:
            return undo_last_operation(self.log_path)

        batch_records = [
            r
            for r in records
            if r.get("batch_id") == target_batch_id and r.get("status") == "committed"
        ]

        rollback_logs: list[str] = []
        succeeded = 0
        failed = 0

        for r in reversed(batch_records):
            ok, msg = _rollback_single_record(r)
            rollback_logs.append(msg)
            if ok:
                r["status"] = "rolled_back"
                succeeded += 1
            else:
                failed += 1

        self._save_log(records)

        if succeeded == 0:
            return (
                False,
                f"[撤销拦截] 批次 [{target_batch_id}] 未能回滚任何项（拦截/失败 {failed} 项）：\n"
                + "\n".join(rollback_logs),
            )
        if failed > 0:
            return (
                False,
                f"[部分回滚] 批次 [{target_batch_id}] 成功 {succeeded} 项、拦截/失败 {failed} 项：\n"
                + "\n".join(rollback_logs),
            )
        return (
            True,
            f"[撤销成功] 已原子回滚批次 [{target_batch_id}]（共 {succeeded} 项）：\n"
            + "\n".join(rollback_logs),
        )


# --- 兼容 main 分支的函数式 API ---

def load_undo_log(log_path: Path = DEFAULT_LOG_PATH) -> list[dict[str, Any]]:
    return UndoManager(log_path)._load_log()


def save_undo_log(records: list[dict[str, Any]], log_path: Path = DEFAULT_LOG_PATH) -> None:
    UndoManager(log_path)._save_log(records)


def record_transaction(
    action_type: Literal["rename", "move", "create_file", "write_overwrite"],
    src_path: str,
    dst_path: str = "",
    log_path: Path = DEFAULT_LOG_PATH,
    batch_id: str = "",
) -> TransactionRecord:
    return UndoManager(log_path).record_action(
        batch_id=batch_id, action_type=action_type, src=src_path, dst=dst_path
    )


def get_last_committed_transaction(
    log_path: Path = DEFAULT_LOG_PATH,
) -> tuple[int, dict[str, Any]] | tuple[None, None]:
    history = load_undo_log(log_path)
    for idx in range(len(history) - 1, -1, -1):
        if history[idx].get("status") == "committed":
            return idx, history[idx]
    return None, None


def undo_last_operation(log_path: Path = DEFAULT_LOG_PATH) -> tuple[bool, str]:
    """单步撤销引擎（兼容旧版无 batch_id 事务日志）。"""
    history = load_undo_log(log_path)
    idx, tx = get_last_committed_transaction(log_path)
    if idx is None or tx is None:
        return False, "[撤销失败] 当前没有可撤销的磁盘操作"

    tx_id = tx.get("tx_id", "未知ID")
    ok, msg = _rollback_single_record(tx)
    if not ok:
        return False, msg

    history[idx]["status"] = "rolled_back"
    save_undo_log(history, log_path)
    return True, f"[撤销成功] 已回滚事务 [{tx_id}]\n{msg}"
