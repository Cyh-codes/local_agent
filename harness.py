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

    def is_already_read(self, file_path: str) -> bool:
        clean_path = str(Path(file_path).resolve()).lower()

        if clean_path in self.read_file:
            return True
        self.read_file.add(clean_path)
        return False


if __name__ == "__main__":
    guard = ActionLoopGuard()

    # 第一次读 not_exist.txt
    print("第一次执行", guard.check("read_file", "not_exist.txt"))
    # 第二次又读一模一样的文件
    print("第二次执行", guard.check("read_file", "not_exist.txt"))
    # 第三次读个不同的文件
    print("第三次执行", guard.check("read_file", "is_exist.txt"))

    ctx = ExecutionContext()
    print("第一次读plan.md", ctx.is_already_read("plan.md"))
    print("重复读plan.md", ctx.is_already_read("plan.md"))
    print("读另外的TODO.md", ctx.is_already_read("TODO.md"))
