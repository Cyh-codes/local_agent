"""
harness.py - LocalDesk Agent 状态机外骨骼（确定性护栏层）

三大核心护栏：
1. ActionLoopGuard：拦截连续重复撞墙动作，防止 7B 小模型陷入死循环。
2. ExecutionContext：记录已读文件与真实物理变更印记（Ground Truth）。
3. VerificationGate：事实门禁——当用户要求变更文件、模型口头宣称完成但真实物理变更数为 0 时硬性驳回 finish。
"""

import json
from pathlib import Path
from typing import Any


class ActionLoopGuard:
    """连续重复动作防环器：签名相同时拦截，允许对同一文件翻页或更换参数。"""

    def __init__(self, max_repeats: int = 1):
        self.max_repeats = max(1, max_repeats)
        self.last_action: tuple[str, str] | None = None
        self.repeat_count: int = 0

    @staticmethod
    def build_signature(action: str, args: str | dict[str, Any]) -> tuple[str, str]:
        if isinstance(args, dict):
            normalized = json.dumps(args, ensure_ascii=False, sort_keys=True).strip().lower()
        else:
            normalized = str(args).strip().lower()
        return (action.strip().lower(), normalized)

    def check(self, action: str, target_or_args: str | dict[str, Any]) -> bool:
        """返回 True 表示放行；返回 False 表示检测到连续重复撞墙，应拦截。"""
        current = self.build_signature(action, target_or_args)
        if current == self.last_action:
            self.repeat_count += 1
            if self.repeat_count >= self.max_repeats:
                return False
            return True

        self.last_action = current
        self.repeat_count = 0
        return True

    def reset(self) -> None:
        self.last_action = None
        self.repeat_count = 0


class ExecutionContext:
    """单次任务的事实上下文：记录真实物理变更与已读文件集合。"""

    def __init__(self):
        self.read_file: set[str] = set()
        self.physical_mutations: list[str] = []

    def record_mutation(self, description: str) -> None:
        self.physical_mutations.append(description)

    def is_already_read(self, file_path: str) -> bool:
        clean_path = str(Path(file_path).resolve()).lower()
        if clean_path in self.read_file:
            return True
        self.read_file.add(clean_path)
        return False


class VerificationGate:
    """事实门禁：基于底层物理变更印记，杜绝小模型空口谎报已完成。"""

    MUTATION_KEYWORDS = (
        "创建",
        "新建",
        "写入",
        "生成",
        "重命名",
        "改名",
        "移动",
        "删除",
        "清理",
        "修改",
        "保存",
        "同步",
        "撤销",
        "回滚",
    )

    CLAIM_SUCCESS_KEYWORDS = (
        "已创建",
        "成功新建",
        "写入了",
        "成功写入",
        "成功完成新建",
        "已经新建",
        "成功重命名",
        "已重命名",
        "已改名",
        "已清理",
        "完成写入",
        "生成了",
        "已生成",
        "已同步",
        "已移动",
        "已删除",
        "已撤销",
        "已完成重命名",
        "已完成修改",
    )

    @classmethod
    def assert_completion(
        cls,
        user_query: str,
        final_answer: str,
        physical_mutations_count: int,
    ) -> tuple[bool, str]:
        demands_mutation = any(kw in user_query for kw in cls.MUTATION_KEYWORDS)
        claim_success = any(ck in final_answer for ck in cls.CLAIM_SUCCESS_KEYWORDS)

        if demands_mutation and claim_success and physical_mutations_count == 0:
            return False, (
                "[安全门禁驳回 (Ground Truth Rejection)]: 系统检测到你宣称已完成文件变更，"
                "但在物理环境中并未检测到任何真实工具执行印记（physical_mutations == 0）！"
                "严禁凭空捏造完成状态！请立即调用对应工具真实落盘，或在 final_answer 中如实说明失败原因。"
            )
        return True, ""
