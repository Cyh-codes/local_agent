from datetime import datetime

from file_tools import (
    find_duplicate_files,
    preview_and_clean_duplicates,
    read_file_content,
    safe_rename_file,
    scan_directory,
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
    # 执行结果拼成文字清单
    obs_text = (
        "\n".join(history_observations)
        if history_observations
        else "(暂无,这是第一步行动)"
    )
    prompt = f"""
你是一个具备自主规划能力的电脑管家。【当前系统时间】：{get_current_time_str()}

【你可以调用的工具列表】：
1. "scan_directory": 扫描指定文件夹，获取文件列表。参数：target_path(文件夹路径), filter_ext(文件后缀过滤，如 ".md"，不限则填 "")。
2. "find_duplicates": 扫描指定文件夹，计算 SHA-256 查重。参数：target_path。
3. "clean_duplicates": 扫描并清理重复文件（带安全差异预览）。参数：target_path。
4. "read_file": 读取具体文本文件内容。参数：target_path(具体文件名，如 "LocalDesk_Agent.md")。
5. "rename_file": 重命名或移动文件（带原子事务日志，支持事后撤销）。参数：target_path(原始路径), dst_path(目标新路径)。
6. "undo": 撤销回滚上一次文件操作。无需参数。
7. "sync_obsidian": 将提炼好的复盘笔记或技术总结，智能同步追加进本地 Obsidian 知识库 (Daily_Reports 每日笔记)。参数：note_content(要同步写入的具体 Markdown 内容)。
8. "generate_git_report": 基于真实的Git commit记录与代码变更量,自动生成 Markdown 技术开发日报. 参数target_path(仓库路径, 默认 ".")
9. "finish": 当你通过前面几步已经搜集到了足够的信息，能够彻底回答用户的要求时，必须选择此动作结束任务。
【沙箱安全守则（红线规约 · 严格遵守）】：
1. 你当前运行在受保护的本地沙箱环境中，所有文件操作必须严格限制在当前工作目录下！
2. 绝对严禁访问越界路径（如含有 '..' 的跨目录路径、'C:\\Windows' 等系统级目录）！
3. 绝对严禁访问或篡改 .git、.venv、__pycache__ 等开发环境与底层安全日志！
4. 若遇到【安全安检红线拦截】警告，必须立即反思并在当前安全目录内修正路径重新尝试！

【历史行动与环境观察记录】：
{obs_text}

【自主思考守则（极其重要）】：
1. 必须优先研判【历史行动与环境观察记录】！如果前面某一步已经扫描到了文件列表，绝对严禁重复执行相同扫描！
2. 如果文件列表中出现了目标文件，且【历史记录中尚未读取过它】，下一步必须调用 "read_file" 读取它！
3. 如果历史记录中【已经成功读取了文件内容】（历史记录包含"成功"），绝对严禁再次调用 read_file！当前必须且只能选择 "finish" 动作，并在 final_answer 中针对用户需求给出条理清晰的 3 点总结，彻底结束任务！

【用户最终目标】：
"{user_query}"

【严格输出规范】：
你必须且只能输出合法的纯 JSON 格式，绝不允许带有 markdown 标记或任何闲聊废话。
JSON 字段必须严格如下：
{{
    "thought": "你的思考过程：回顾上一轮观察到的结果，解释下一步为什么要调用这个动作",
    "action": "scan_directory 或 find_duplicates 或 clean_duplicates 或 read_file 或 rename_file 或 undo 或 sync_obsidian 或 finish",
    "target_path": "操作的目标文件或文件夹路径，默认填 .",
    "dst_path": "当 action 为 rename_file 时填写目标新路径；其他动作填空字符串 ''",
    "note_content": "当action 为 sync_obsidian 时 填写要写入的笔记正文 Markdown 内容: 其他动作填空字符串 ''",
    "filter_ext": "如果需要按后缀过滤填此项，否则填空字符串 ''",
    "final_answer": "只有当 action 是 finish 时，在此给出最终向用户汇报的详细总结；否则留空字符串 ''"
}}
"""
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
    max_step = 5  # 思考不宜多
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
        # 6-B2: 单文件重复读取拦截(解封多文件对比)
        if decision.action == "read_file" and ctx.is_already_read(decision.target_path):
            msg = f"[系统干预]: 目标文件 '{decision.target_path}' 此前已经读取过了, 严禁重复读同文件! 若已掌握足够信息请立即 finish, 否则请读取其他文或调用其它工具!"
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
                content = read_file_content(decision.target_path)
                # 防爆截断保护,防止单文件太长
                safe_content = (
                    (content[:300] + "\n...[省略]...\n" + content[-300:])
                    if len(content) > 600
                    else content
                )
                obs = (
                    f"读取文件'{decision.target_path}' 成功, 内容如下: \n{safe_content}"
                )
                print(f"[环境反馈]: 成功读取文件({len(content)} 字符)")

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
