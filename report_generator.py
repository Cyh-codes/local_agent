import json
from datetime import datetime
from pathlib import Path

from git_tools import aggregate_git_evidence, get_git_log_numstat
from test_llm import ask_local_llm


def generate_daily_report(
    repo_path: str = ".", since: str = "today", output_dir: str = "reports"
) -> str:
    """
    基于 Git 真实证据链，利用大模型提炼并自动生成 Markdown 技术开发日报。
    """
    print(f"\n [git日报] 正在提取 Git 仓库证据: {repo_path} (范围: {since})")

    # 抓取提交与代码量化数据
    commits = get_git_log_numstat(repo_path=repo_path, since=since)

    # 防御性降级,今日未提交,拿最近5次
    if not commits:
        print("[提示] 今日无提交, 获取最近历史5条记录...")
        commits = get_git_log_numstat(repo_path=repo_path, since="", max_count=5)
    if not commits:
        return "[错误] 仓库未检测到 Git 记录,无法生成日报"

    # 压缩聚合量化事实
    evidence = aggregate_git_evidence(commits)
    evidence_json = json.dumps(evidence, ensure_ascii=False, indent=2)

    # 组装严谨技术日报提示词
    current_date = datetime.now().strftime("%Y-%m-%d")
    prompt = f"""你是一名资深技术研发主管。请根据下方提供的 Git 代码变更客观证据，为开发者编写一份专业、客观、条理分明的高质量 Markdown 技术开发日报。
    【客观证据链数据 (JSON)】：{evidence_json}
    【日报排版要求】：
    请严格输出一份标准 Markdown 文档，必须包含以下四个层级清晰的模块：
    # 📅 研发技术日报 ({current_date})
        ## 一、 今日核心攻坚与业务进展
            - 结合 Commit 信息与修改的文件，提炼总结出完成了哪些核心特性或 Bug 修复（言简意赅，突出技术亮点，杜绝无意义的空话流水账）。
        ## 二、 代码变动与量化指标
            - 📊 **总提交次数**：{evidence["total_commits"]} 次
            - 📁 **影响文件数**：{evidence["total_files_changed"]} 个
            - 📈 **代码变动量**：增加 +{evidence["total_lines_added"]} 行 / 删除 -{evidence["total_deleted"] if "total_deleted" in evidence else evidence["total_lines_deleted"]} 行（净变动 {evidence["net_lines_change"]:+} 行）
        ## 三、 核心变更文件与改动强度
            - 列出证据中变动最密集的前 3~5 个文件，并简要推测其涉及的架构或逻辑。
        ## 四、 明日规划与待办建议
            - 根据今日的代码修改痕迹，给出 1~2 条后续开发、测试或重构的合理建议。
    请直接输出 Markdown 正文，不要包含任何开场白或结尾废话：
    """
    print("[分析提炼中...] 正在呼叫本地大模型生成...")
    report_content = ask_local_llm(prompt)

    # 清洗可能存在的顶层的markdown包装
    clean_report = report_content.strip()
    if clean_report.startswith("```markdown"):
        clean_report = clean_report.removeprefix("```markdown")
    elif clean_report.startswith("```"):
        clean_report = clean_report.removeprefix("```")
        clean_report = clean_report.removesuffix("```").strip()

    # 创建reports目录并落盘
    out_dir_path = Path(repo_path) / output_dir
    out_dir_path.mkdir(parents=True, exist_ok=True)

    target_file = out_dir_path / f"daily_report_{current_date}.md"
    with open(target_file, "w", encoding="utf-8") as f:
        f.write(clean_report)

        return (
            f"今日git工作汇报已成功生成并落盘\n"
            f"保存路径: {target_file} \n"
            f"事实证据: 基于 {evidence['total_commits']} 真实提交 /代码变动 {evidence['net_lines_change']}:+ 行"
        )


if __name__ == "__main__":
    print("=" * 50)
    print("[测试] 独立运行git日报")
    print("=" * 50)
    result = generate_daily_report(".", since="today")
    print("\n" + result)
