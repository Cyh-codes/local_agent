from pathlib import Path


class ActionLoopGuard:
    def __init__(self):
        self.last_action = None

    def check(self, action: str, target_path: str) -> bool:
        current = (action, str(target_path.strip().lower()))

        if current == self.last_action:
            return False
        self.last_action = current
        return True


class ExecutionContext:
    def __init__(self):
        self.read_file = set()
        self.physical_mutations = []  # 记录物理变更操作列表

    def record_mutation(self, description: str):
        self.physical_mutations.append(description)

    def is_already_read(self, file_path: str) -> bool:
        clean_path = str(Path(file_path).resolve()).lower()

        if clean_path in self.read_file:
            return True
        self.read_file.add(clean_path)
        return False


class VerificationGate:
    @staticmethod
    def assert_completion(
        user_query: str, final_answer: str, physical_mutations_count: int
    ) -> tuple[bool, str]:
        # 用户是否有写/改操作要求
        mutation_keywords = [
            "创建",
            "新建",
            "写入",
            "生成",
            "重命名",
            "移动",
            "删除",
            "清理",
        ]
        demands_mutation = any(kw in user_query for kw in mutation_keywords)

        # 模型是否宣称已成功完成
        claim_success_keywords = [
            "已创建",
            "成功新建",
            "写入了",
            "成功完成新建",
            "已经新建",
            "成功重命名",
            "已清理",
            "完成写入",
            "生成了",
        ]
        claim_success = any(ck in final_answer for ck in claim_success_keywords)

        # 核心矛盾: 用户要求变更 + 模型吹嘘完成 但底层真实物理执行 == 0
        if demands_mutation and claim_success and physical_mutations_count == 0:
            return False, (
                "[安全门禁驳回 (Ground Truth Rejection)]: 系统检测到你宣称已完成文件变更, "
                "但在物理环境中并未检测到任何真实工具执行印记! 严禁凭空捏造事实欺骗用户!"
                "你必须在 final_answer 中如实坦诚: 由于当前系统缺乏对应工具或受安全限制, 未能完成变更操作!"
            )
        return True, ""


if __name__ == "__main__":
    guard = ActionLoopGuard()

    # 第一次读 not_exist.txt
    print("第一次执行", guard.check("read_file", "not_exist.txt"))
    # 第二次又读一模一样的文件
    print("第二次执行", guard.check("read_file", "not_exist.txt"))
    # 第三次读个不同的文件
    print("第三次执行", guard.check("read_file", "is_exist.txt"))

    ctx = ExecutionContext()
    print("第一次读 README.md", ctx.is_already_read("README.md"))
    print("重复读 README.md", ctx.is_already_read("README.md"))
    print("读另外的 BENCHMARK_REPORT.md", ctx.is_already_read("BENCHMARK_REPORT.md"))
