"""
LocalDesk Agent - 沙箱安全防护中枢
拦截路径依赖 保护开发资产
"""

from pathlib import Path


# 定义安全异常层次(方便agent_loop 精准捕获)
class SandboxError(Exception):
    # 沙箱异常基类
    pass


class SandboxViolationError(SandboxError):
    # 路径穿越越界异常
    pass


class SensitivePathError(SandboxError):
    # 敏感系统/开发资产保护异常
    pass


# 获取沙箱基准目录(当前目录绝对路径)
DEFAULT_SANDBOX_ROOT = Path(__file__).parent.resolve()

# 敏感目录黑名单
PROTECTED_DIRS = {
    ".git",
    ".venv",
    "__pycache__",
    ".idea",
    ".vscode",
}

# 敏感核心文件黑名单
PROTECTED_FILES = {
    ".undo_log.json",
    ".env",
    "id_rsa",
}

# 高危扩展名黑名单
DANGEROUS_EXTENSION = {
    ".exe",
    ".ps1",
    ".cmd",
    ".bat",
    ".sh",
}


def validate_safe_path(
    target_path: str | Path,
    sandbox_root: str | Path = None,
    allow_nonexistent: bool = False,
) -> Path:
    """
    沙箱核心路径安检门 (Defense in Depth 纵深防御)
    :param target_path: 待检测的目标路径（字符串或 Path 对象）
    :param sandbox_root: 沙箱根目录，默认采用 DEFAULT_SANDBOX_ROOT
    :param allow_nonexistent: 是否允许目标文件尚不存在（如 rename 的目标路径允许不存在）
    :return: 经过层层安检、消除一切穿越符号的纯净 Path 对象
    """
    # 空路径防御
    if not target_path or not str(target_path).strip():
        raise SandboxError("[安全拦截] 路径参数不能为空")

    # 确定沙箱根目录
    root = Path(sandbox_root).resolve() if sandbox_root else DEFAULT_SANDBOX_ROOT

    # 绝对路径解析
    raw_path = Path(target_path)
    if raw_path.is_absolute():
        resolved_path = raw_path.resolve()
    else:
        # 是相对路径,以沙箱根目录为基点
        resolved_path = (root / raw_path).resolve()

    # 囚禁校验(终结Path Traversal)
    if not resolved_path.is_relative_to(root):
        raise SandboxViolationError(
            f"[安全红线拦截] 路径穿越越界! 目标 {target_path} 超出沙箱根目录 {root}"
        )

    # 敏感目录黑名单(检查路径每个父目录层级)
    for part in resolved_path.parts:
        if part.lower() in {d.lower() for d in PROTECTED_DIRS}:
            raise SensitivePathError(f"[安全红线拦截] 严禁触碰敏感资产目录: {part}")

    # 敏感核心文件黑名单（比对文件名本身）
    if resolved_path.name.lower() in {f.lower() for f in PROTECTED_FILES}:
        raise SensitivePathError(
            f"[安全红线拦截] 严禁触碰核心底层文件: {resolved_path.name}"
        )

    # 高危扩展名校验(防止模型使用重命名跑危险脚本或程序)
    if resolved_path.suffix.lower() in DANGEROUS_EXTENSION:
        raise SensitivePathError(
            f"[安全红线拦截] 检测到高危扩展名 {resolved_path.suffix} 禁止"
        )

    # 存在行校验(只在需要文件存在时检查)
    if not allow_nonexistent and not resolved_path.exists():
        raise FileNotFoundError(f"[路径不存在] 沙箱内未找到文件 {target_path}")

    return resolved_path


if __name__ == "__main__":
    print("=" * 50)
    print("[测试沙箱安检....]")
    print("=" * 50)

    # 1.正常放行测试
    safe = validate_safe_path("Readme.md")
    print(f"合法路径放行: {safe}")

    # 2.模拟黑客越界测试
    try:
        validate_safe_path("../../Windows/System32")
    except SandboxViolationError as e:
        print(f"成功拦截越界: {e}")

    # 3.模拟路径错误或空
    try:
        validate_safe_path(" ")
    except SandboxError as e:
        print(f"路径传入错误 {e}")

    # 4.模拟敏感文件渗透
    try:
        validate_safe_path("1.bat")
    except SensitivePathError as e:
        print(f"成功拦截敏感文件: {e}")

    # 5.模拟文件不存在
    try:
        validate_safe_path("1.txt")
    except FileNotFoundError as e:
        print(f"路径传入错误 {e}")
