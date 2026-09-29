from typing import Literal

from pydantic import BaseModel, Field


class AgentDecision(BaseModel):
    """
    大模型决策的结构化安检图纸。
    模型吐出的任何数据，必须经过这个模具的严格检验。
    """

    # 动作可选项
    action: Literal[
        "scan_directory", "find_duplicates", "clean_duplicates", "read_file", "chat"
    ] = Field(
        description="要执行的动作: scan_directory(扫描文件), find_duplicates(仅查重), clean_duplicates(查重并安全清理), read_file(读取文本文件内容), chat(闲聊)"
    )

    # 路径为默认当前目录 "."
    target_path: str = Field(
        default=".", description="操作目标文件夹路径: 默认当前目录"
    )

    # 文件后缀过滤，如 ".md", ".py"
    filter_ext: str = Field(
        default="", description="按文件后缀过滤，例如 '.md'、'.py'，若无需过滤则留空字符串"
    )

    # 闲聊: chat: 回复放到这
    reply_text: str = Field(default="", description="不调用任何工具, 直接回复用户文字")


if __name__ == "__main__":
    print("=" * 50)
    print("[测试: Pydantic 数据安检和拦截]")
    print("=" * 50)

    # test1: 核验是否输出合规 JSON 字符串
    good_json = '{"action": "find_duplicates", "target_path": "."}'
    print("\n[test1] 送检数据中....")
    # model_validate_json 会自动拆包JSON并检查
    decision = AgentDecision.model_validate_json(good_json)
    print("✅ 通过!!!")
    print("为你解析对象属性")
    print(f"动作名称: {decision.action}")
    print(f"目标路径: {decision.target_path}")

    # test2 模拟模型幻觉,编了个破坏性指令
    bad_json = '{"action": "destroy_computer", "target_path": "D:temp"}'
    print("\n[test2] 送检非法/幻觉数据")
    try:
        AgentDecision.model_validate_json(bad_json)
    except Exception as e:
        print("!!! 拦截非法指令 !!!")
        print("报错详情如下:")
        print(e)
