"""
LocalDesk Agent - Obsidian 知识库生态桥接器 (D13 核心组件)
实现受控挂载点安检、YAML Frontmatter 注入与智能非破坏性追加
"""

from datetime import datetime
import os
from pathlib import Path

from sandbox import (
    SandboxError,
    SensitivePathError,
)

# 知识库基准根目录（优先读取环境变量 OBSIDIAN_VAULT_ROOT，未设置时默认当前工作目录下 ./obsidian_vault）
_DEFAULT_VAULT_ROOT = (Path.cwd() / "obsidian_vault").resolve()
OBSIDIAN_VAULT_ROOT = Path(
    os.getenv("OBSIDIAN_VAULT_ROOT", str(_DEFAULT_VAULT_ROOT)).strip() or str(_DEFAULT_VAULT_ROOT)
).expanduser().resolve()
PROTECTED_VAULT_DIRS = {".obsidian", ".trash", ".git"}


def validate_vault_path(
    target_path: str | Path, allow_nonexistent: bool = True
) -> Path:

    # 相对路径,以OBSIDIAN_VAULT_ROOT为基准解析
    raw_path = Path(target_path)
    resolved_path = (
        raw_path.resolve()
        if raw_path.is_absolute()
        else (OBSIDIAN_VAULT_ROOT / raw_path).resolve()
    )

    if not resolved_path.is_relative_to(OBSIDIAN_VAULT_ROOT):
        raise SandboxError(f"拦截敏感路径 {target_path}")

    for part in resolved_path.parts:
        if part.lower() in PROTECTED_VAULT_DIRS:
            raise SensitivePathError(f"拦截敏感资产目录 {part}")

    if not allow_nonexistent and not resolved_path.exists():
        raise FileNotFoundError(f"未找到文件 {target_path}")

    return resolved_path


def build_frontmatter(tags: list[str] = None, source: str = "Local-Agent") -> str:
    """
    构造 Obsidian 标准 YAML Frontmatter
    """
    if tags is None:
        tags = ["daily", "local-agent"]

    current_date = datetime.now().strftime("%Y-%m-%d")
    tag_lines = "\n".join([f"  - {t}" for t in tags])

    return f"---\ndate: {current_date}\ntags:\n{tag_lines}\nsource:{source}\n---\n"


def sync_daily_til_to_vault(content: str, date_str: str = None) -> tuple[bool, str]:
    """
    将日报或复盘内容智能同步至 Obsidian Vault 的 Daily_Reports 目录
    智能防覆盖：已存在则追加，不存在则新建
    """
    if not date_str:
        date_str = datetime.now().strftime("%Y-%m-%d")

    # 目标相对路径
    rel_path = Path("Daily_Reports") / f"Daily_Report_{date_str}.md"

    # 经过挂载点安检门校验
    safe_target = validate_vault_path(rel_path, allow_nonexistent=True)

    # 确保父目录存在
    safe_target.parent.mkdir(parents=True, exist_ok=True)

    if safe_target.exists():
        with open(safe_target, "a", encoding="utf-8") as f:
            append_content = f"\n\n ---\n Local-Agent复盘 \n --- \n\n {content}"
            f.write(f"{append_content}")
    else:
        with open(safe_target, "w", encoding="utf-8") as f:
            e = build_frontmatter()
            append_content = f"{e}\n\n ---\n Local-Agent复盘 \n --- \n\n {content}"
            f.write(f"{append_content}")

    return True, f"成功同步至 Obsidian: {safe_target.name}"


if __name__ == "__main__":
    print("=" * 50)
    print("测试 Obsidian 挂载点与同步工具...")
    print("=" * 50)

    # 测试写条笔记
    test_content = "- [今日手敲]完成 D13 obsidian_tools.py 挂载沙箱与增量追加! -"
    ok, msg = sync_daily_til_to_vault(test_content)
    print(f"结果: {msg}")
