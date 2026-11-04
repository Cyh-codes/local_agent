"""
agent.py - LocalDesk Agent 认知调度中枢
实现 step 迭代、带 Example 的格式纠偏自愈与 Trajectory 轨迹落盘
"""

import json
from pathlib import Path
from exceptions import Submitted, LimitsExceeded, FormatError
from model_client import LocalModel
from environment import LocalDeskEnvironment


class LocalDeskAgent:
    def __init__(self, model: LocalModel, env: LocalDeskEnvironment, max_steps: int = 8, trajectory_path: Path = Path("last_run.traj.json")):
        self.model = model
        self.env = env
        self.max_steps = max_steps
        self.trajectory_path = trajectory_path
        self.messages: list[dict] = []
        self.n_consecutive_format_errors = 0
        self.max_format_errors = 3

    def run(self, task: str) -> str:
        """主执行循环"""
        self.messages = [
            {
                "role": "system",
                "content": (
                    "你是一个高效严谨的本地电脑管家。\n"
                    "你有权限通过 tool_calls 探索和整理本地文件。\n"
                    "工作准则：\n"
                    "1. 每次行动前必须在思考中阐明意图；\n"
                    "2. 严禁全量吞吐大文件，必须针对性按行阅读；\n"
                    "3. 确认任务全部完成后，必须调用 'finish' 工具提交汇报。"
                )
            },
            {"role": "user", "content": f"任务目标: {task}"}
        ]

        print(f"\n🚀 [Agent 任务启动]: {task}\n{'='*55}")

        step = 0
        final_result = "任务未在步数内完成"

        while True:
            step += 1
            if step > self.max_steps:
                print(f"🛑 [安全熔断] 达到最大步数上限 ({self.max_steps})，强制终止。")
                break

            print(f"\n--- 思考轮次 [{step}/{self.max_steps}] ---")
            try:
                self.step()
                # 只要有一步正常完成，连续格式错误计数清零
                self.n_consecutive_format_errors = 0

            except Submitted as e:
                print(f"\n🎉 [任务达成汇报]:\n{e.message}\n{'='*55}")
                final_result = e.message
                break

            except FormatError as e:
                self.n_consecutive_format_errors += 1
                print(f"⚠️ [格式报警 {self.n_consecutive_format_errors}/{self.max_format_errors}]: {e.message}")

                if self.n_consecutive_format_errors >= self.max_format_errors:
                    print("🛑 [格式死循环熔断] 7B 模型连续格式错误超限，安全着陆。")
                    break

                # 核心自愈：给出精简人话 + 立即提供标准范例 (In-Context Learning Few-shot)
                healing_feedback = (
                    f"【系统纠偏】: {e.message}\n"
                    f"请务必严格通过 tool_calls 触发工具！正确示例如下：\n"
                    f'scan_directory(target_path=".", filter_ext=".md")\n'
                    f'read_file(target_path="README.md", line_start=1, line_count=30)'
                )
                self.messages.append({"role": "user", "content": healing_feedback})

            finally:
                # 借鉴 mini-swe-agent: 每一步落盘轨迹，保证可重现与可审计
                self.save_trajectory()

        return final_result

    def step(self):
        # 1. 询问模型
        assistant_msg = self.model.query(self.messages)
        self.messages.append(assistant_msg)

        tool_calls = assistant_msg.get("tool_calls", [])

        # 2. 依次执行工具并回传结果
        for tc in tool_calls:
            fn = tc["function"]
            print(f"🔧 [动作执行]: {fn['name']} -> 参数: {fn['arguments']}")

            exec_res = self.env.execute(fn)
            obs_content = exec_res["output"] if exec_res["returncode"] == 0 else exec_res["exception_info"]

            print(f"👁️ [环境反馈]:\n{obs_content[:180]}...")

            # 结构化回传 tool 角色消息
            self.messages.append({
                "role": "tool",
                "tool_call_id": tc.get("id", "call_default"),
                "name": fn["name"],
                "content": obs_content
            })

    def save_trajectory(self):
        """将完整交互历史落盘为 .traj.json，用于调试与 Benchmark 评测"""
        data = {
            "max_steps": self.max_steps,
            "total_messages": len(self.messages),
            "messages": self.messages
        }
        self.trajectory_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

