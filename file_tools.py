import hashlib
from pathlib import Path

from send2trash import send2trash

from sandbox import SandboxError, validate_safe_path
from undo_manager import record_transaction


def scan_directory(folder_path: str, extension: str = "") -> list[dict]:
    """
    递归扫描指定目录下的所有文件，提取基础元数据。

    :param folder_path: 要扫描的文件夹路径字符串
    :param extension: 可选的文件后缀过滤（如 '.md' 或 'md'），为空则扫描所有文件
    :return: 包含所有文件信息的字典列表，每个文件一个字典
    """

    # 沙箱安全检查:防御路径穿越和越界扫描
    target_dir = validate_safe_path(folder_path)

    # 特殊情况考虑:路径不存在 / 不是文件夹
    if not target_dir.exists() or not target_dir.is_dir():
        print(f"[警告] 路径不存在或不是有效目录:{folder_path}")
        return []

    # 规范化后缀格式，如 'md' -> '.md'
    target_ext = extension.strip().lower()
    if target_ext and not target_ext.startswith("."):
        target_ext = f".{target_ext}"

    file_list = []

    # rglob("*") 递归查找当前目录和所有子目录
    for item in target_dir.rglob("*"):
        # 排除关键系统/环境目录（防止扫描并误删 .git、.venv、__pycache__）
        if any(part in [".git", ".venv", "__pycache__"] for part in item.parts):
            continue

        # 收集文件,排除文件夹本身
        if item.is_file():
            # 后缀过滤
            if target_ext and item.suffix.lower() != target_ext:
                continue

            # 提取文件 关键元数据
            file_info = {
                "name": item.name,
                "path": str(item.resolve()),
                "size_bytes": item.stat().st_size,
                "extension": item.suffix.lower(),
            }
            file_list.append(file_info)

    return file_list


def calculate_sha256(file_path: str) -> str:
    """
    计算指定文件的 SHA-256 数字指纹（哈希值）。
    采用 8KB 分块流式读取，杜绝大文件爆内存。

    :param file_path: 目标文件的绝对路径
    :return: 64位的十六进制哈希字符串
    """
    # 用SHA-256计算器
    hasher = hashlib.sha256()

    try:
        # 二进制只读模式('rb')打开文件
        # with open 自动关闭文件,放死锁
        with open(file_path, "rb") as f:
            while True:
                # 每次只读 8 kb
                chunk = f.read(8192)

                # chunk为空即读完
                if not chunk:
                    break

                hasher.update(chunk)
            return hasher.hexdigest()
    except (PermissionError, FileNotFoundError) as e:
        print(f"[跳过] 无法读取文件 --> {file_path}: {e}")
        return ""


def find_duplicate_files(folder_path: str) -> dict[str, list[str]]:
    """
    扫描指定文件夹，精准揪出所有内容完全相同的重复文件。
    """
    # 调用扫描所有文件的工具
    all_files = scan_directory(folder_path)

    # 新建个空集合来 比对指纹和路径
    fingerprint_map = {}

    print(f"\n[开始查重 正在比对 {len(all_files)} 个文件的内容指纹]")

    for f in all_files:
        # 0字节文件跳过
        if f["size_bytes"] == 0:
            continue
        file_path = f["path"]
        # 调用哈希查重工具
        fp = calculate_sha256(file_path)
        if not fp:
            continue

        if fp not in fingerprint_map:
            fingerprint_map[fp] = []

        fingerprint_map[fp].append(file_path)

    duplicates = {}
    for fp, paths in fingerprint_map.items():
        if len(paths) > 1:
            duplicates[fp] = paths

    return duplicates


def safe_delete_file(file_path: str) -> bool:
    """
    将指定文件安全移入操作系统回收站（非硬删除，随时可还原）。
    :param file_path: 待删除文件的路径
    :return: True 表示成功丢入回收站，False 表示删除失败
    """
    path_obj = Path(file_path)
    # 1,防御检查
    if not path_obj.exists():
        print(f"[警告] 文件不存在,跳过 {file_path}")
        return False

    try:
        # 调用底层接口, resolve()转为绝对物理路径
        send2trash(str(path_obj.resolve()))
        print(f"[已移入回收站]--> {path_obj.name}")
        return True
    except Exception as e:
        print(f"[错误] 无法删除文件 {path_obj.name}: {e}")
        return False


def preview_and_clean_duplicates(duplicates: dict[str, list[str]]) -> int:
    """
    展示重复文件清理的差异预览（Diff Preview），并触发人工确认（HITL）。
    每组重复文件中，默认第 1 个作为原件保留，其余标记为待清理副本。
    :param duplicates: find_duplicate_files 返回的查重字典
    :return: 实际成功清理的文件数量
    """
    if not duplicates:
        print("\n [attention] 没有重复文件,无需清理")
        return 0
    to_keep = []
    to_delete = []

    # 自动规划,保留一个
    for fp, paths in duplicates.items():
        to_keep.append(paths[0])
        for copy_path in paths[1:]:
            to_delete.append(copy_path)

    # 打印差异预览
    print("\n" + "=" * 50)
    print("[Diff Preview] 重复文件清理规划")
    print("=" * 50)
    print(f"发现 {len(duplicates)}组重复文件,规划如下: ")

    print("\n [原件] 不动")
    for p in to_keep:
        print(f" 保留--> {p}")

    print("\n [副件] 移入回收站")
    for d in to_delete:
        print(f" 清理 --> {d}")

    # 人工审核
    confirm = input("\n [注意] 核对预览,是否确认删除以上副本? (y/n)").strip().lower()

    if confirm != "y":
        print("[取消] 文件不动")
        return 0
    print("\n [得到许可] --> 安全移入回收站...")
    success_count = 0
    for d in to_delete:
        if safe_delete_file(d):
            success_count += 1

    print(f"\n [完成] 共将 {success_count}个 副本移入回收站")
    return success_count


def read_file_content(file_path: str, max_chars: int = 2000) -> str:
    """
    安全读取文本文件内容，支持编码自动降级，并内置防爆截断器。
    :param file_path: 目标文本文件路径
    :param max_chars: 允许读取的最大字符数（默认 2000 字符，防爆上下文）
    :return: 提取出的纯文本内容
    """
    # 沙箱安全检查: 抛出Error拦截
    path_obj = validate_safe_path(file_path)

    # 防御检查: 存在且是文件
    if not path_obj.exists() or not path_obj.is_file():
        return f"[错误] 文件不存在或文件不有效: {file_path}"

    content = ""
    # utf-8 失败则gbk
    try:
        content = path_obj.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        try:
            content = path_obj.read_text(encoding="gbk", errors="ignore")
        except Exception as e:
            return f"[错误] 文件编码无法解析: {e}"

    # 上下文分段分析
    if len(content) > max_chars:
        truncated = content[:max_chars]
        return (
            truncated
            + f"\n\n [提示: 文件内通过过长 共{len(content)}, 一般截取 {max_chars} 供分析]"
        )

    return content


def safe_rename_file(src_path: str, dst_path: str) -> tuple[bool, str]:
    """
    安全重命名/移动文件,并在执行物理变更前自动记录逆向补偿事务
    """
    # 严格双向沙箱安检
    try:
        src = validate_safe_path(src_path, allow_nonexistent=False)
        dst = validate_safe_path(dst_path, allow_nonexistent=True)
    except SandboxError as se:
        return False, str(se)

    if not src.exists():
        return False, f"源文件不存在: {src_path}"
    if dst.exists():
        return False, f"目标路径已存在同名文件:{dst_path}, 为防止妨碍已取消操作"

    try:
        # 1,记账落盘
        record_transaction(action_type="rename", src_path=str(src), dst_path=str(dst))
        # 物理重命名
        dst.parent.mkdir(parents=True, exist_ok=True)
        src.rename(dst)
        return (
            True,
            f"成功将 {src.name} 重命名为 {dst.name} \n 事务已记录,随时可撤销回滚!",
        )
    except Exception as e:
        return False, f"重命名异常: {e}"


if __name__ == "__main__":
    print("=" * 50)
    print("【实战测试：抓出电脑里的重复文件】")
    print("=" * 50)

    # 1. 故意制造两个名字完全不同，但内容 100% 相同的测试文件
    with open("secret_a.txt", "w", encoding="utf-8") as f:
        f.write("这是秘密内容，看你能不能查出重复！")

    with open("secret_b.txt", "w", encoding="utf-8") as f:
        f.write("这是秘密内容，看你能不能查出重复！")

    # 2. 启动查重程序！
    dup_results = find_duplicate_files(".")

    print(f"\n[检测完毕] 共发现 {len(dup_results)} 组重复文件：\n")
    for fp, paths in dup_results.items():
        print(f"相同指纹: {fp}")
        for p in paths:
            print(f"重复文件: {p}")
        print("-" * 40)

    # 3. 启动实战测试：安全清理与人工确认（HITL）
    if dup_results:
        preview_and_clean_duplicates(dup_results)
