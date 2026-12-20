"""
exceptions.py - Agent 控制流中断异常体系
借鉴 mini-swe-agent: 统一使用继承体系穿透深层调用栈
"""

class InterruptAgentFlow(Exception):
    """中断 Agent 主循环的基类异常"""
    def __init__(self, message: str, extra: dict | None = None):
        self.message = message
        self.extra = extra or {}
        super().__init__(message)


class Submitted(InterruptAgentFlow):
    """当 Agent 成功完成任务并提交最终汇报时抛出"""
    pass


class LimitsExceeded(InterruptAgentFlow):
    """当 Agent 步数超限或运行超时时抛出"""
    pass


class FormatError(InterruptAgentFlow):
    """当模型未调用工具、输出非法参数时抛出（携带标准 Example 引导自愈）"""
    pass
