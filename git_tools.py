import json
import subprocess
from datetime import datetime, timedelta
from pathlib import Path


def get_git_log_numstat(
    repo_path: str = ".", since: str = "today", max_count: int = 50
) -> list[dict]:
    """
    Extract git commit history and line modification statistics (--numstat).

    :param repo_path: Path to the target git repository.
    :param since: Date filter ('today', 'yesterday', 'YYYY-MM-DD', or empty for no date limit).
    :param max_count: Maximum number of commits to retrieve.
    :return: List of parsed commit dictionaries.
    """
    repo_dir = Path(repo_path).resolve()
    if not repo_dir.exists() or not (repo_dir / ".git").exists():
        print(f"[Warning] Invalid git repository path: {repo_path}")
        return []

    # Build since argument
    cmd = ["git", "-C", str(repo_dir), "log", f"-n{max_count}", "--numstat", "--date=iso"]

    if since == "today":
        today_start = datetime.now().strftime("%Y-%m-%d 00:00:00")
        cmd.append(f"--since={today_start}")
    elif since == "yesterday":
        yesterday_start = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d 00:00:00")
        cmd.append(f"--since={yesterday_start}")
    elif since:
        cmd.append(f"--since={since}")

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )
    except Exception as e:
        print(f"[Error] Failed to execute git log: {e}")
        return []

    raw_output = result.stdout
    if not raw_output.strip():
        return []

    return parse_git_numstat_output(raw_output)


def parse_git_numstat_output(raw_output: str) -> list[dict]:
    """
    Parse raw output from `git log --numstat --date=iso`.
    """
    commits = []
    current_commit = None
    lines = raw_output.splitlines()

    for line in lines:
        line_stripped = line.strip()

        if line_stripped.startswith("commit "):
            # Commit header: start a new commit block
            if current_commit:
                commits.append(current_commit)

            commit_hash = line_stripped.split()[1]
            current_commit = {
                "hash": commit_hash,
                "short_hash": commit_hash[:7],
                "author": "",
                "date": "",
                "message": "",
                "files": [],
                "total_added": 0,
                "total_deleted": 0,
            }
        elif current_commit:
            if line_stripped.startswith("Author:"):
                current_commit["author"] = line_stripped.removeprefix("Author:").strip()
            elif line_stripped.startswith("Date:"):
                current_commit["date"] = line_stripped.removeprefix("Date:").strip()
            elif line.startswith("    "):
                # Commit message line (indented by 4 spaces)
                msg_line = line.strip()
                if msg_line:
                    if current_commit["message"]:
                        current_commit["message"] += f" | {msg_line}"
                    else:
                        current_commit["message"] = msg_line
            elif "\t" in line:
                # File numstat line: <added>\t<deleted>\t<filepath>
                parts = line.split("\t")
                if len(parts) >= 3:
                    added_str, deleted_str, file_path = parts[0].strip(), parts[1].strip(), parts[2].strip()
                    try:
                        added = int(added_str)
                    except ValueError:
                        added = 0  # Binary files or special entries
                    try:
                        deleted = int(deleted_str)
                    except ValueError:
                        deleted = 0

                    current_commit["files"].append({
                        "file": file_path,
                        "added": added,
                        "deleted": deleted,
                    })
                    current_commit["total_added"] += added
                    current_commit["total_deleted"] += deleted

    if current_commit:
        commits.append(current_commit)

    return commits


def aggregate_git_evidence(commits: list[dict]) -> dict:
    """
    Compress and aggregate raw commit records into a compact evidence structure.
    Suitable for prompt injection or daily report generation.
    """
    total_added = sum(c["total_added"] for c in commits)
    total_deleted = sum(c["total_deleted"] for c in commits)
    all_files = set()
    file_change_counts: dict[str, int] = {}

    summaries = []
    for c in commits:
        for f in c["files"]:
            filename = f["file"]
            all_files.add(filename)
            file_change_counts[filename] = file_change_counts.get(filename, 0) + (f["added"] + f["deleted"])

        summaries.append({
            "short_hash": c["short_hash"],
            "date": c["date"],
            "message": c["message"],
            "added": c["total_added"],
            "deleted": c["total_deleted"],
            "files_count": len(c["files"]),
        })

    # Sort files by modification intensity
    top_files = sorted(file_change_counts.items(), key=lambda x: x[1], reverse=True)

    return {
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "total_commits": len(commits),
        "total_files_changed": len(all_files),
        "total_lines_added": total_added,
        "total_lines_deleted": total_deleted,
        "net_lines_change": total_added - total_deleted,
        "top_modified_files": [{"file": f, "changes": count} for f, count in top_files[:10]],
        "commit_summaries": summaries,
    }


def export_git_evidence_json(
    repo_path: str = ".", output_file: str = "git_daily_evidence.json", since: str = "today"
) -> str:
    """
    Export aggregated git commit evidence to a JSON file.

    :param repo_path: Git repository path.
    :param output_file: Destination file path for evidence JSON.
    :param since: Date filter.
    :return: Summary string of the operation.
    """
    commits = get_git_log_numstat(repo_path=repo_path, since=since)
    evidence = aggregate_git_evidence(commits)

    out_path = Path(repo_path) / output_file
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(evidence, f, ensure_ascii=False, indent=2)

    return (
        f"[Git 证据导出成功] 目标: {out_path.name} | "
        f"Commit 数: {evidence['total_commits']} | "
        f"涉及文件: {evidence['total_files_changed']} | "
        f"代码净增: {evidence['net_lines_change']:+} 行"
    )


if __name__ == "__main__":
    print("=" * 60)
    print("【D8 验收测试】Git 提交与代码变更统计器")
    print("=" * 60)

    # 1. 抓取今日 Git 记录
    today_commits = get_git_log_numstat(".", since="today")
    print(f"\n[1] 今日提交数量: {len(today_commits)} 条")
    for c in today_commits:
        print(f" - [{c['short_hash']}] {c['date']} | +{c['total_added']} -{c['total_deleted']} | {c['message']}")

    # 2. 聚合统计
    evidence = aggregate_git_evidence(today_commits)
    print("\n[2] 聚合证据数据:")
    print(f" - 涉及文件数: {evidence['total_files_changed']}")
    print(f" - 总增加行数: +{evidence['total_lines_added']}")
    print(f" - 总删除行数: -{evidence['total_lines_deleted']}")
    print(f" - 代码净增减: {evidence['net_lines_change']:+} 行")

    # 3. 导出证据 JSON
    result_msg = export_git_evidence_json(".", since="today")
    print(f"\n[3] 导出结果: {result_msg}")
