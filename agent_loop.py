from datetime import datetime
from file_tools import (
    find_duplicate_files,
    preview_and_clean_duplicates,
    read_file_content,
    scan_directory,
)
from schema import AgentDecision
from test_llm import ask_local_llm


def get_current_time_str() -> str:
    weekdays = ["星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"]
    now = datetime.now()
    return f"{now.strftime('%Y-%m-%d %H:%M')} {weekdays[now.weekday()]}"


def build_prompt(user_query: str) -> str:
    # 把用户模糊需求,和可调用工具组装成 严格 Prompt
    prompt = f"""
你是一个智能电脑桌面管家。【当前系统时间】：{get_current_time_str()}
你拥有以下五个可调用的动作：
1. "scan_directory": 扫描指定文件夹，查看里面的文件列表。参数：target_path(文件夹路径), filter_ext(文件后缀过滤，如 ".md"、".py"，若查看全部则留空 "")。
2. "find_duplicates": 扫描指定文件夹，使用 SHA-256 哈希算法揪出重复文件（仅查看，不删除）。参数是 target_path。
3. "clean_duplicates": 扫描指定文件夹并清理重复文件（会弹出安全差异预览并请求人工确认）。参数是 target_path。
4. "read_file": 读取并分析某个具体文本文件的内容。参数 target_path 必须填写具体文件名（如 "plan.md"）。
5. "chat": 如果用户的输入只是日常打招呼、提问或闲聊，不需要操作电脑文件，选择此动作。
【严格输出规范】
你必须且只能输出严格的纯 JSON 格式，绝不允许包含任何开场白、废话或 markdown 标记。
JSON 结构必须严格符合以下定义：
{{
    "action": "scan_directory 或 find_duplicates 或 clean_duplicates 或 read_file 或 chat",
    "target_path": "要操作的文件夹或文件路径，默认填 .",
    "filter_ext": "如果用户指定了查看特定后缀(如.md或.py)，填写对应后缀如 '.md'；若未指定则填空字符串 ''",
    "reply_text": "如果 action 是 chat，在此写回复；否则留空字符串"
}}
用户当前指令："{user_query}"
"""
    return prompt


def run_agent(user_query: str):
    """
    智能体大脑运转中枢：接收人话 -> 模型决策 -> 海关安检 -> 调动工具 -> 汇报结果
    """
    print(f"\n [用户指令]: {user_query}")
    print("[思考中...] --> 呼叫本地模型")

    # 组装考卷发给Ollama
    prompt = build_prompt(user_query)
    raw_reply = ask_local_llm(prompt)

    # 清洗数据,剥去幻觉错误JSON
    clean_json = raw_reply.strip()
    clean_json = clean_json.removeprefix("```json")
    clean_json = clean_json.removeprefix("```")
    clean_json = clean_json.removesuffix("```")
    clean_json = clean_json.strip()

    # 送入 Pydantic 安检
    try:
        decision = AgentDecision.model_validate_json(clean_json)
    except Exception as e:
        print(f"[安检拦截] 模型输出违规: {e}")
        print(f"模型原始吐出文字: {raw_reply}")
        return

    ext_info = f" | 后缀: {decision.filter_ext}" if decision.filter_ext else ""
    print(f"[决策完成] 动作: {decision.action} | 目标路径: {decision.target_path}{ext_info}")

    # 根据通过决策,派发任务
    if decision.action == "scan_directory":
        ext_tip = f" (后缀过滤: {decision.filter_ext})" if decision.filter_ext else ""
        print(f"--> 正在执行扫描: {decision.target_path}{ext_tip} ....")
        files = scan_directory(decision.target_path, extension=decision.filter_ext)
        print(f"扫描完成! 共发现 {len(files)} 个匹配文件:")
        if decision.filter_ext or len(files) <= 15:
            for f in files:
                print(f" - 文件: {f['name']} ({f['size_bytes']} 字节)")
        else:
            for f in files[:10]:
                print(f" - 文件: {f['name']} ({f['size_bytes']} 字节)")
            print(f"... 等共 {len(files)} 个文件（仅展示前 10 个）")

    elif decision.action == "find_duplicates":
        print(f"--> 正在启动查重: {decision.target_path} ...")
        dups = find_duplicate_files(decision.target_path)
        print(f"查重完成! 共发现 {len(dups)}组重复文件")
        for fp, paths in dups.items():
            print(f"指纹: {fp[:16]}....")
            for p in paths:
                print(f"路径重复: {p}")

    elif decision.action == "clean_duplicates":
        print(f"--> 正在启动重复文件安全清理: {decision.target_path} ...")
        dups = find_duplicate_files(decision.target_path)
        preview_and_clean_duplicates(dups)

    elif decision.action == "read_file":
        print(f"--> 读取目标文件: {decision.target_path}")
        file_text = read_file_content(decision.target_path)

        # 防御: 读取失败拦截
        if file_text.startswith("[错误]"):
            print(file_text)
            return

        # 智能提炼,大模型分析总结
        print("[阅读提炼中...] --> 文件读取成功,正在让大模型分析总结...")
        current_time = get_current_time_str()
        analysis_prompt = f"""
        你是一个专业的电脑智能管家。请根据下方提供的文件内容与当前系统时间，针对用户的指令做出清晰、条理分明的回答或总结。
        【当前系统时间】：{current_time}
        【分析规则】：如果内容包含任务清单，"[x]" 代表已完成项，"[ ]" 代表待办项。回答"今天/下一步"时请结合当前时间与完成状态进行研判。
        【用户指令】："{user_query}"
        【文件内容】（来自 {decision.target_path}）：
        \"\"\"
        {file_text}
        \"\"\"
        请给出你的回答：
        """
        final_summary = ask_local_llm(analysis_prompt)
        print(f"\n [报告]: \n {final_summary.strip()}")

    elif decision.action == "chat":
        print(f"[回复]: {decision.reply_text}")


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
