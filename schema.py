from typing import Literal

from pydantic import BaseModel, Field


class ToolCallDecision(BaseModel):
    """
    原生 ReAct 多轮思考决策契约图纸。
    每一轮循环，模型都必须输出：
    1. thought: 刚才看到了什么，当前在想什么，下一步打算怎么做
    2. action: 要调用的具体工具，或者任务已经完成(finish)
    3. target_path: 工具操作目标
    4. filter_ext: 可选的文件后缀过滤
    5. final_answer: 当 action 为 finish 时，汇总给用户的最终答案
    """

    thought: str = Field(
        description="思考过程: 评估当前已获取的观察信息, 推演下一步行动意图"
    )
    action: Literal[
        "scan_directory",
        "find_duplicates",
        "clean_duplicates",
        "read_file",
        "rename_file",
        "write_file",
        "batch_rename",
        "undo",
        "sync_obsidian",
        "generate_git_report",
        "finish",
    ] = Field(
        description="选择调用的工具: 若任务已全部解决无需再调工具,则必须选择 finish"
    )
    target_path: str = Field(
        default=".", description="操作的目标文件或者文件夹路径,默认为当前目录 '.'"
    )
    filter_ext: str = Field(
        default="", description="按文件后缀过滤, 如'.md', '.py', 不限则留空"
    )
    dst_path: str = Field(
        default="",
        description="当action为rename_file时的新目标文件路径; 其他动作留空 ''",
    )
    file_content: str = Field(
        default="",
        description="当 action 为 write_file 时要写入的文件正文内容"
    )
    rename_mappings: list[dict] = Field(
        default_factory=list,
        description="当 action 为 batch_rename 时的映射列表 [{'src': '...', 'dst': '...'}]"
    )
    keyword: str = Field(
        default="",
        description="当 action 为 read_file 时可选的搜索关键词"
    )
    chunk_index: int = Field(
        default=1,
        description="当 action 为 read_file时读取的页码块序号"
    )

    note_content: str = Field(
        default="",
        description="当action为sync_obsidian时,要同步的笔记正文 Markdown内容; 其他动作为空 ''",
    )
    final_answer: str = Field(
        default="",
        description="当action 为 finish 时在此给出最终完整回复总结: 否则留空",
    )


if __name__ == "__main__":
    print("=" * 50)
    print("[测试: Pydantic 数据安检和拦截]")
    print("=" * 50)

    # test1: 核验是否输出合规 JSON 字符串
    good_json = '{"thought": "用户想查看重复文件夹,我需要调用查重工具.", "action": "find_duplicates", "target_path": "."}'
    print("\n[test1] 送检数据中....")
    # model_validate_json 会自动拆包JSON并检查
    decision = ToolCallDecision.model_validate_json(good_json)
    print("通过!!!")
    print("为你解析对象属性")
    print(f"动作名称: {decision.action}")
    print(f"目标路径: {decision.target_path}")

    # test2 模拟模型幻觉,编了个破坏性指令
    bad_json = '{"action": "destroy_computer", "target_path": "D:temp"}'
    print("\n[test2] 送检非法/幻觉数据")
    try:
        ToolCallDecision.model_validate_json(bad_json)
    except Exception as e:
        print("!!! 拦截非法指令 !!!")
        print("报错详情如下:")
        print(e)

    # test3 验证ReAct 多轮思考结构
    print("\n[test3] 验证ReActToolCallDeciison...")
    sample_json = """{
    "thought": "我需要先看看当前目录有哪些文件夹,然后在决定读哪一个.",
    "action": "scan_directory",
    "target_path": ".",
    "filter_ext": ".md",
    "final_answer": ""
    }"""
    react_decision = ToolCallDecision.model_validate_json(sample_json)
    print(f" 思考链: {react_decision.thought}")
    print(f" 决定动作: {react_decision.action}")
