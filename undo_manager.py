import json
import shutil
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

# 默认日志文件: 存在项目根目录的隐藏文件
DEFAULT_LOG_PATH = Path(".undo_log.json")


# 事务数据-->Pydantic安检
class TransactionRecord(BaseModel):
    """
    单次原子操作事务卡片
    记录操作前后路径和反向补偿动作,确保每次磁盘变更可追溯
    """

    # 事务流水号(唯一)
    tx_id: str = Field(
        default_factory=lambda: (
            datetime.now().strftime("%Y%m%d_%H%M%S_") + uuid.uuid4().hex[:6]
        ),
        description="全局唯一流水号",
    )

    action_type: Literal["rename", "move", "create_file", "write_overwrite"] = Field(description="操作类型")
    src_path: str = Field(description="原始文件路径或操作目标")
    dst_path: str = Field(default="", description="目标文件路径或备份快照文件路径")

    # 时间戳记录
    timestamp: str = Field(
        default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H%M%S"),
        description="记录生成时间",
    )

    # 事务状态: committed(已提交待回滚) 或 rolled_back(已撤销)
    status: Literal["committed", "rolled_back"] = Field(
        default="committed", description="事务状态"
    )


# 日志读取与落盘
def load_undo_log(log_path: Path = DEFAULT_LOG_PATH) -> list[dict[str, Any]]:
    """
    读取日志文件
    防御要求:如果文件不存在,返回空列表 [], 绝不让程序报错崩溃!
    """
    if not log_path.exists():
        return []
    with open(log_path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_undo_log(
    records: list[dict[str, Any]], log_path: Path = DEFAULT_LOG_PATH
) -> None:
    """
    将事务列表安全写入磁盘
    """
    with open(log_path, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)


# 记录一次新事务
def record_transaction(
    action_type: Literal["rename", "move", "create_file", "write_overwrite"],
    src_path: str,
    dst_path: str = "",
    log_path: Path = DEFAULT_LOG_PATH,
) -> TransactionRecord:
    """
    记账函数:构造一个Transaction,将其追加到历史日志并保存
    """
    tx = TransactionRecord(
        action_type=action_type, src_path=src_path, dst_path=dst_path
    )
    history_list = load_undo_log(log_path)
    history_list.append(tx.model_dump())
    save_undo_log(history_list, log_path)
    return tx

# 寻找上次未撤销事务
def get_last_committed_transaction(log_path: Path = DEFAULT_LOG_PATH) -> tuple[int, dict[str, Any]] | tuple[None, None]:
    """
    倒序遍历日志列表,找到最近的状态为 committed 的事务记录及其索引
    如果全已撤销或无日志,返回(None, None)
    """
    history = load_undo_log(log_path)
    for idx in range(len(history)-1, -1, -1):
        if history[idx].get("status") == "committed":
            return idx, history[idx]
    return None, None

# 核心原子回滚
def undo_last_operation(log_path: Path=DEFAULT_LOG_PATH) -> tuple[bool, str]:
    """
    单步撤销核心引擎:
    1,倒序提取 最近一条 committed事务
    2,执行三道防御性安检(存在,目标冲突)
    3,逆向物理补偿恢复(shutil.move)
    4,翻转事务状态为 rolled_back 并 持久化保存: return(结果成败汇报字符串)
    """
    history = load_undo_log(log_path)
    idx, tx = get_last_committed_transaction(log_path)

    # 防御检查1: 是否有可撤销记录
    if idx is None or tx is None:
        return False, "[撤销失败] 当前没有可撤销的磁盘操作"

    tx_id = tx.get("tx_id", "未知ID")
    action_type = tx.get("action_type")
    src_path = Path(tx.get("src_path", ""))
    dst_path = Path(tx.get("dst_path", ""))

    # 支持 rename 与 move 逆向补偿
    if action_type in ["rename", "move"]:
        # 防御检查2: 当前文件是否存在(即原 dst_path 是否存在)
        if not dst_path.exists():
            return False, f"[撤销失败] 目标文件 {dst_path} 不存在"

        # 防御检查3: 原路径是否有同名碰撞(防覆盖)
        if src_path.exists():
            return False, f"[撤销失败] 原位置 {src_path} 有同名文件"

        # 物理逆向补偿操作: 将 dst 移动回 src
        try:
            # 确保原目录如果被删除了, 能够自动重建父目录
            src_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(dst_path), str(src_path))
        except Exception as e:
            return False, f"[回滚物理执行异常] 还原文件失败: {e}"

        # 事务状态反转与落盘更新
        history[idx]["status"] = "rolled_back"
        save_undo_log(history, log_path)

        return True, f"[撤销成功] 已回滚事务 [{tx_id}] \n 成功将 {dst_path.name} 恢复为 {src_path.name}"

    elif action_type == "create_file":
        # 新建文件的撤销：直接物理删除
        target = src_path
        if target.exists():
            try:
                target.unlink()
            except Exception as e:
                return False, f"[回滚物理执行异常] 删除新建文件失败: {e}"
        history[idx]["status"] = "rolled_back"
        save_undo_log(history, log_path)
        return True, f"[撤销成功] 已回滚事务 [{tx_id}] \n 成功删除新建文件 {target.name}"

    elif action_type == "write_overwrite":
        # 覆盖写入的撤销：从备份快照文件还原
        target = src_path
        backup = dst_path
        if not backup.exists():
            return False, f"[撤销失败] 备份快照文件不存在: {backup}"
        try:
            shutil.copy2(str(backup), str(target))
            backup.unlink()  # 还原后清理快照
        except Exception as e:
            return False, f"[回滚物理执行异常] 快照还原失败: {e}"

        history[idx]["status"] = "rolled_back"
        save_undo_log(history, log_path)
        return True, f"[撤销成功] 已回滚事务 [{tx_id}] \n 成功从快照还原文件 {target.name}"

    return False, f"[撤销失败] 不支持撤销的动作类型: {action_type}"




if __name__ == "__main__":
    print("=" * 50)
    print("测试第一步: 事务记录与日志落盘")
    print("=" * 50)

    test_log = Path(".test_log.json")

    # 模拟一次重命名记账
    tx = record_transaction(
        action_type="rename",
        src_path="old_name.txt",
        dst_path="new_name.txt",
        log_path=test_log,
    )

    print(f"生成事务ID: {tx.tx_id}")
    print(f"事务状态: {tx.status}")

    # 验证读取
    logs = load_undo_log(test_log)
    print(f"从磁盘读取日志条数: {len(logs)}")
    print(f"磁盘内容明细: {logs}")

    print("\n" + "=" * 50)
    print("测试第二步: 真实物理文件一键回滚与状态翻转")
    print("=" * 50)

    test_src = Path("test_draft.txt")
    test_dst = Path("test_archived.txt")

    # 1. 创建测试文件
    test_src.write_text("这是原始测试内容", encoding="utf-8")
    print(f"1. 创建文件: {test_src.name}")

    # 2. 模拟真实物理重命名 + 记账
    test_src.rename(test_dst)
    tx2 = record_transaction(
        action_type="rename",
        src_path=str(test_src),
        dst_path=str(test_dst),
        log_path=test_log,
    )
    print(f"2. 模拟重命名: {test_src.name} -> {test_dst.name}，生成事务: {tx2.tx_id}")
    print(f"   此时 dst 存在? {test_dst.exists()} | src 存在? {test_src.exists()}")

    # 3. 执行撤销回滚
    success, msg = undo_last_operation(log_path=test_log)
    print(f"3. 执行回滚: 成功={success}\n   {msg}")
    print(f"   此时 dst 存在? {test_dst.exists()} | src 存在? {test_src.exists()}")

    # 4. 验证日志状态
    updated_logs = load_undo_log(test_log)
    print(f"4. 回滚后事务状态: {updated_logs[-1]['status']}")

    # 5. 再次回滚 (防空栈/已全部回滚安检)
    success2, msg2 = undo_last_operation(log_path=test_log)
    print(f"5. 再次尝试回滚: 成功={success2} | 提示: {msg2}")

    # 清理测试文件
    if test_src.exists():
        test_src.unlink()
    if test_dst.exists():
        test_dst.unlink()
    if test_log.exists():
        test_log.unlink()
    print("\n临时测试文件与日志已全部清理干净！")
