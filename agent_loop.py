from datetime import datetime

from file_tools import (
    find_duplicate_files,
    preview_and_clean_duplicates,
    read_file_content,
    safe_rename_file,
    scan_directory, write_file_content, batch_rename_files,
)
from harness import ActionLoopGuard, ExecutionContext, VerificationGate
from obsidian_tools import sync_daily_til_to_vault
from sandbox import SandboxError
from schema import ToolCallDecision
from test_llm import ask_local_llm
from undo_manager import undo_last_operation


def get_current_time_str() -> str:
    weekdays = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
    now = datetime.now()
    return f"{now.strftime('%Y-%m-%d %H:%M')} {weekdays[now.weekday()]}"


def build_prompt(user_query: str, history_observations: list[str]) -> str:
    """
    组装 ReAct 认知提示词
    注入时间 + 可用工具白名单 + 历史执行观察记录 + 强类型 JSON 规范
    """
    obs_text = (
        "\n".join(history_observations)
        if history_observations
        else "(暂无，这是第一步行动)"
    )
    prompt = f"""你是一个高效的本地电脑管家。【当前系统时间】：{get_current_time_str()}

【你可以调用的工具】：
1. "scan_directory": 扫描目录获取文件列表。参数：target_path(路径), filter_ext(后缀过滤如".md",不限填"")。
2. "find_duplicates": 扫描目录并通过哈希查重。参数：target_path。
3. "clean_duplicates": 清理重复文件（带确认）。参数：target_path。
4. "read_file": 读取具体文本文件。参数：target_path(文件路径), chunk_index(分块页码，默认1), keyword(搜索关键词，不限填"")。
5. "write_file": 创建新文件或覆盖写入已有文件。参数：target_path(目标文件路径), file_content(写入的完整正文内容)。
6. "batch_rename": 单步批量重命名多个文件。参数：rename_mappings(格式如[{{"src":"原路径","dst":"新路径"}}])。
7. "rename_file": 重命名或移动单文件。参数：target_path(原路径), dst_path(新路径)。
8. "undo": 撤销上一次文件操作。无需参数。
9. "sync_obsidian": 将复盘或总结追加到 Obsidian 知识库。参数：note_content(Markdown内容)。
10. "generate_git_report": 分析 Git 记录生成技术日报。参数：target_path(仓库路径，默认".")。
11. "finish": 任务已完成时汇报最终答案。参数：final_answer(完整汇报总结)。

【历史环境观察记录】：
{obs_text}

【用户最终目标】：
"{user_query}"

【输出要求】：
直接输出纯 JSON，绝不输出任何 Markdown 标记或闲聊。格式：
{{
    "thought": "简短分析当前进展与下一步动机",
    "action": "选择上述工具名称之一，若已掌握全部结果则选择 finish",
    "target_path": "操作目标路径，默认为 .",
    "dst_path": "重命名新路径，其他动作填 ''",
    "file_content": "写入文件的正文内容，其他动作填 ''",
    "rename_mappings": "批量改名列表，如 [{{'src': 'a.txt', 'dst': 'b.txt'}}]，其他动作填 []",
    "keyword": "read_file 时的搜索关键词，无则填 ''",
    "chunk_index": 1,
    "note_content": "同步 Obsidian 的内容，其他动作填 ''",
    "filter_ext": "后缀过滤如 '.md'，不限填 ''",
    "final_answer": "action为finish时在此给出面向用户的完整总结汇报，否则填 ''"
}}"""
    return prompt


def run_agent(user_query: str):
    """
    原生 ReAct 智能体多轮运转中枢：
    初始化记忆 -> 循环(思考 -> 安检 -> 执行 -> 观察 -> 累加记忆) -> finish 汇报
    """
    print(f"\n{'=' * 50}")
    print(f"S-T-A-R-T [任务启动]: {user_query}")
    print(f"{'=' * 50}")

    guard = ActionLoopGuard()
    ctx = ExecutionContext()

    # 1:初始化属于本轮的历史观察记忆和安全熔断步数
    observations: list[str] = []
    max_step = 8  # 适度放宽最大步数，支持多文件翻页比对与组合任务
    for step in range(1, max_step + 1):
        print(f"\n --- 思考轮次 [{step}/{max_step}] ---")

        # 2:组装携带历史记忆提示词,呼叫电脑管家
        prompt = build_prompt(user_query, observations)
        raw_reply = ask_local_llm(prompt)

        # 3:清洗Markdown 标记
        clean_json = raw_reply.strip()
        clean_json = clean_json.removeprefix("```json").removeprefix("```")
        clean_json = clean_json.removesuffix("```").strip()

        # 4:Pydantic 数据安检拦截
        try:
            decision = ToolCallDecision.model_validate_json(clean_json)
        except Exception as e:
            print(f"[安检拦截] 模型输出不合规: {e}")
            # 报错作为观察给模型,下一轮自我纠错
            observations.append(
                f"第 {step} 步格式错误: 请严格输出合规 JSON, 报错详情: {e}"
            )
            continue

        # 5:打印 AI想的,决定做的
        print(f"[思考 thought]: {decision.thought}")
        print(f"[动作 action]: {decision.action}")
        print(f"[目标 target]: {decision.target_path}")

        # 6-A: 核心终止判断 (终点站): 挂载 PI 事实门禁核验物理变动, 杜绝凭空捏造谎报!
        if decision.action == "finish":
            passed, reject_msg = VerificationGate.assert_completion(
                user_query=user_query,
                final_answer=decision.final_answer,
                physical_mutations_count=len(ctx.physical_mutations),
            )
            if not passed:
                print("\n [门禁拦截] 发现模型谎报完成,执行强制驳回! ")
                observations.append(reject_msg)
                continue
            print("\n" + "=" * 50)
            print("[任务圆满完成] 最终汇报:")
            print("=" * 50)
            print(decision.final_answer.strip())
            break

        # 6-B1: 动作死循环防撞墙拦截(ActionLoopGuard)
        if not guard.check(decision.action, decision.target_path):
            msg = f"[系统干预]: 你已连续重复发起 ({decision.action}, {decision.target_path}), 严禁死循环撞墙! 请立即反思更换西东方向或收敛总结!"
            print(f"\n{msg}")
            observations.append(msg)
            continue
        # 6-B2: 单文件重复读取拦截(解封多文件对比，但允许不同 chunk_index 翻页或 keyword 搜索)
        if decision.action == "read_file" and not decision.keyword and decision.chunk_index == 1:
            if ctx.is_already_read(decision.target_path):
                msg = f"[系统干预]: 目标文件 '{decision.target_path}' 首页此前已经读取过了! 若需要查看后续内容请指定 chunk_index 翻页，或指定 keyword 检索匹配行；若已掌握足够信息请立即 finish!"
                print(f"\n{msg}")
                observations.append(msg)
                continue

        # 7:调度本地真实工具,捕获环境观察结果
        obs = ""
        try:
            if decision.action == "scan_directory":
                files = scan_directory(
                    decision.target_path, extension=decision.filter_ext
                )
                file_names = [f["name"] for f in files]
                obs = f"扫描路径 '{decision.target_path}' 完成，共找到 {len(files)} 个文件: {file_names}。请从列表中研判目标文件是否存在并决定下一步！"
                print(f"[环境反馈]: 扫描到{len(files)} 个文件")

            elif decision.action == "find_duplicates":
                dups = find_duplicate_files(decision.target_path)
                obs = f"查重完成,共发现{len(dups)}组重复文件. 详情: {dups}"

            elif decision.action == "clean_duplicates":
                dups = find_duplicate_files(decision.target_path)
                preview_and_clean_duplicates(dups)
                ctx.record_mutation("清理重复文件")
                obs = "重复文件清理流程已触发并由人工确认完毕"

            elif decision.action == "read_file":
                content, meta = read_file_content(
                    decision.target_path,
                    chunk_index=decision.chunk_index,
                    keyword=decision.keyword,
                )
                obs = (
                    f"读取文件'{decision.target_path}' 成功 [元数据: {meta}], 内容如下: \n{content}"
                )
                print(f"[环境反馈]: 成功读取文件 ({meta})")

            elif decision.action == "rename_file":
                ok, msg = safe_rename_file(decision.target_path, decision.dst_path)
                if ok:
                    ctx.record_mutation(
                        f"重命名文件: {decision.target_path} -> {decision.dst_path}"
                    )
                obs = msg
                print(f"[环境反馈]: {msg}")

            elif decision.action == "undo":
                ok, msg = undo_last_operation()
                if ok:
                    ctx.record_mutation("执行撤销回滚")
                obs = msg
                print(f"[环境反馈]: {msg}")

            elif decision.action == "sync_obsidian":
                content_to_sync = decision.note_content or decision.thought
                ok, msg = sync_daily_til_to_vault(content_to_sync)
                if ok:
                    ctx.record_mutation("同步文件到Obsidian")
                obs = msg
                print(f"[环境反馈]: {msg}")

            elif decision.action == "write_file":
                ok, msg = write_file_content(decision.target_path, decision.file_content)
                if ok:
                    ctx.record_mutation(f"新建/写入文件: {decision.target_path}")
                obs = msg
                print(f"[环境反馈]: {msg}")

            elif decision.action == "batch_rename":
                ok, msg, count = batch_rename_files(decision.rename_mappings)
                if ok:
                    ctx.record_mutation(f"批量重命名 {count} 个文件")
                obs = msg
                print(f"[环境反馈]: {msg}")

            elif decision.action == "generate_git_report":
                from report_generator import generate_daily_report

                report_msg = generate_daily_report(
                    repo_path=decision.target_path if decision.target_path else ".",
                    since="today",
                )
                ctx.record_mutation("生成Git开发日报")
                obs = f"Git 日报生成结果: \n{report_msg}"
                print("[环境反馈]: 成功生成Git 开发日报")

        except SandboxError as se:
            # 透传具体沙箱异常类名 (如SandboxViolationError 或 SensitivePathError)
            obs = f"[安全红线拦截 - {type(se).__name__}]: {se}"
            print(f"\n[安全红线拦截]: {se}")

        except FileNotFoundError as fe:
            # 明确告诉模型: 找不到文件,就别做无谓尝试了
            obs = f"[系统出错 - FileNotFoundError]: 未在目录中找到文件 '{decision.target_path}', 请检查文件名拼写或向用户说明文件缺失! "
            print(f"\n[文件缺失]: {fe}")

        except Exception as err:
            # 透传真实异常类型与报错字符串
            obs = f"[工具异常 - {type(err).__name__}]: {err}"
            print(f"\n[工具异常]: {err}")

        # 8. 将本轮工具结果当做下一轮准备
        observations.append(
            f"第 {step} 步调用 [{decision.action}] 得到的观察结果: \n{obs}"
        )

    else:
        # 5轮全部耗尽仍未完成,触发熔断
        print("\n [安全熔断] 已达最大思考轮次,强制终止")


if __name__ == "__main__":
    print("=" * 50)
    print("Local Desk 管家上线! ")
    print("=" * 50)
    while True:
        user_text = input("\n 请输入你的指令 >")
        # q/quit/exit/则退出
        if user_text.strip().lower() in ["q", "quit", "exit"]:
            print("bye~~~")
            break

        if not user_text.strip():
            continue

        run_agent(user_text)
