import hashlib
from pathlib import Path


def scan_directory(folder_path: str) -> list[dict]:
    """
    递归扫描指定目录下的所有文件，提取基础元数据。

    :param folder_path: 要扫描的文件夹路径字符串
    :return: 包含所有文件信息的字典列表，每个文件一个字典
    """

    # 把普通字符串转换成现代Path路径对象
    target_dir = Path(folder_path)

    # 特殊情况考虑:路径不存在 / 不是文件夹
    if not target_dir.exists() or not target_dir.is_dir():
        print(f"[警告] 路径不存在或不是有效目录:{folder_path}")
        return []

    file_list = []

    # rglob("*") 递归查找当前目录和所有子目录
    for item in target_dir.rglob("*"):
        # 收集文件,排除文件夹本身
        if item.is_file():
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
        print(f"🔑 相同指纹: {fp}")
        for p in paths:
            print(f"   🚩 重复文件: {p}")
        print("-" * 40)
