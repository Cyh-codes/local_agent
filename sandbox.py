"""
LocalDesk Agent - 沙箱安全防护中枢
纵深防御（Defense in Depth）：阻断路径穿越、保护敏感资产目录/文件、拦截高危可执行后缀。
"""

from pathlib import Path


class SandboxError(Exception):
    """沙箱异常基类"""


class SandboxViolationError(SandboxError):
    """路径穿越越界异常"""


class SensitivePathError(SandboxError):
    """敏感系统/开发资产保护异常"""


# 默认沙箱基准目录（当前项目根目录绝对路径）
DEFAULT_SANDBOX_ROOT = Path(__file__).parent.resolve()

# 敏感目录黑名单（含回滚快照目录，禁止 Agent 篡改历史快照）
PROTECTED_DIRS = {
    ".git",
    ".venv",
    "__pycache__",
    ".idea",
    ".vscode",
    ".localdesk_backup",
}

# 敏感核心文件黑名单
PROTECTED_FILES = {
    ".undo_log.json",
    ".env",
    ".env.local",
    "id_rsa",
    "id_ed25519",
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
    sandbox_root: str | Path | None = None,
    allow_nonexistent: bool = False,
) -> Path:
    """
    沙箱核心路径安检门（Defense in Depth）。

    :param target_path: 待检测的目标路径（字符串或 Path 对象）
    :param sandbox_root: 沙箱根目录，默认采用 DEFAULT_SANDBOX_ROOT
    :param allow_nonexistent: 是否允许目标文件尚不存在（如 write_file / rename 目标路径）
    :return: 经过规范化与安检的绝对 Path 对象
    """
    if not target_path or not str(target_path).strip():
        raise SandboxError("[安全拦截] 路径参数不能为空")

    root = Path(sandbox_root).resolve() if sandbox_root else DEFAULT_SANDBOX_ROOT

    raw_path = Path(str(target_path).strip().strip("'\""))
    resolved_path = raw_path.resolve() if raw_path.is_absolute() else (root / raw_path).resolve()

    # 1. 路径囚禁校验（终结 ../../ Path Traversal 与越界符号链接）
    if not resolved_path.is_relative_to(root):
        raise SandboxViolationError(
            f"[安全红线拦截] 路径穿越越界! 目标 {target_path} 超出沙箱根目录 {root}"
        )

    # 2. 敏感目录黑名单（仅检查沙箱根目录之下的相对路径组件，避免误伤外部父目录名）
    rel_parts = resolved_path.relative_to(root).parts
    protected_dirs_lower = {d.lower() for d in PROTECTED_DIRS}
    for part in rel_parts:
        if part.lower() in protected_dirs_lower:
            raise SensitivePathError(f"[安全红线拦截] 严禁触碰敏感资产目录: {part}")

    # 3. 敏感核心文件黑名单
    if resolved_path.name.lower() in {f.lower() for f in PROTECTED_FILES}:
        raise SensitivePathError(
            f"[安全红线拦截] 严禁触碰核心底层文件: {resolved_path.name}"
        )

    # 4. 高危可执行扩展名拦截
    if resolved_path.suffix.lower() in DANGEROUS_EXTENSION:
        raise SensitivePathError(
            f"[安全红线拦截] 检测到高危扩展名 {resolved_path.suffix}，禁止操作"
        )

    # 5. 存在性校验
    if not allow_nonexistent and not resolved_path.exists():
        raise FileNotFoundError(f"[路径不存在] 沙箱内未找到路径: {target_path}")

    return resolved_path
