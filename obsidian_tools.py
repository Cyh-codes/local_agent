"""
LocalDesk Agent - Obsidian 知识库生态桥接器
实现受控挂载点沙箱（读取 OBSIDIAN_VAULT_ROOT 环境变量）、YAML Frontmatter 注入与无损追加。
"""

import os
from datetime import datetime
from pathlib import Path

from sandbox import DANGEROUS_EXTENSION, SandboxViolationError, SensitivePathError

PROTECTED_VAULT_DIRS = {".obsidian", ".trash", ".git"}


def get_vault_root() -> Path:
    """动态读取 OBSIDIAN_VAULT_ROOT 环境变量，未设置时默认使用当前工作目录下 ./obsidian_vault。"""
    default_root = (Path.cwd() / "obsidian_vault").resolve()
    env_val = os.getenv("OBSIDIAN_VAULT_ROOT", "").strip()
    return Path(env_val).expanduser().resolve() if env_val else default_root


# 兼容旧代码直接导入常量
OBSIDIAN_VAULT_ROOT = get_vault_root()


def validate_vault_path(
    target_path: str | Path,
    allow_nonexistent: bool = True,
    vault_root: str | Path | None = None,
) -> Path:
    """Obsidian Vault 独立挂载点沙箱安检门。"""
    root = Path(vault_root).expanduser().resolve() if vault_root else get_vault_root()

    raw_path = Path(target_path)
    resolved_path = raw_path.resolve() if raw_path.is_absolute() else (root / raw_path).resolve()

    if not resolved_path.is_relative_to(root):
        raise SandboxViolationError(f"[Vault 安全拦截] 路径越界逃逸: {target_path} 超出 Vault 根目录")

    for part in resolved_path.relative_to(root).parts:
        if part.lower() in PROTECTED_VAULT_DIRS:
            raise SensitivePathError(f"[Vault 安全拦截] 严禁触碰敏感资产目录: {part}")

    if resolved_path.suffix.lower() in DANGEROUS_EXTENSION:
        raise SensitivePathError(f"[Vault 安全拦截] 禁止写入高危扩展名: {resolved_path.suffix}")

    if not allow_nonexistent and not resolved_path.exists():
        raise FileNotFoundError(f"[Vault 路径不存在] 未找到文件: {target_path}")

    return resolved_path


def build_frontmatter(tags: list[str] | None = None, source: str = "Local-Agent") -> str:
    """构造 Obsidian 标准 YAML Frontmatter。"""
    if tags is None:
        tags = ["daily", "local-agent"]

    current_date = datetime.now().strftime("%Y-%m-%d")
    tag_lines = "\n".join(f"  - {t}" for t in tags)
    return f"---\ndate: {current_date}\ntags:\n{tag_lines}\nsource: {source}\n---\n"


def sync_daily_til_to_vault(
    content: str,
    date_str: str | None = None,
    vault_root: str | Path | None = None,
) -> tuple[bool, str]:
    """将日报或复盘内容无损同步至 Obsidian Vault 的 Daily_Reports 目录（已存在则追加）。"""
    if not date_str:
        date_str = datetime.now().strftime("%Y-%m-%d")

    rel_path = Path("Daily_Reports") / f"Daily_Report_{date_str}.md"
    safe_target = validate_vault_path(rel_path, allow_nonexistent=True, vault_root=vault_root)
    safe_target.parent.mkdir(parents=True, exist_ok=True)

    if safe_target.exists():
        with open(safe_target, "a", encoding="utf-8") as f:
            f.write(f"\n\n---\n### Local-Agent 复盘追加\n\n{content}\n")
    else:
        with open(safe_target, "w", encoding="utf-8") as f:
            fm = build_frontmatter()
            f.write(f"{fm}\n### Local-Agent 复盘\n\n{content}\n")

    return True, f"成功同步至 Obsidian: {safe_target.name}"
