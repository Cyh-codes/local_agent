import json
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

    # 动作类型: rename / move(只允许)
    action_type: Literal["rename", "move"] = Field(description="操作类型")

    # 正向操作的原路径和新路径
    src_path: str = Field(description="原始文件路径")
    dst_path: str = Field(description="目标文件路径")

    # 时间戳记录
    timetamp: str = Field(
        default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H%M%S"),
        description="记录生成时间",
    )

    # 事务状态: committed(已提交待回滚) 或 rolled_back(已撤销)
    status: Literal["commited", "rolled_back"] = Field(
        default="commited", description="事务状态"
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
    action_type: Literal["rename", "move"],
    src_path: str,
    dst_path: str,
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

    # 清理测试文件
    if test_log.exists():
        test_log.unlink()
        print("临时测试日志已删除")
