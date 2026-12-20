"""
agent.py - LocalDesk Agent 认知调度中枢（工业级三层解耦 + 完整外骨骼接线）

核心闭环：
1. 三层解耦：LocalModel（模型适配）+ LocalDeskEnvironment（沙箱执行）+ LocalDeskAgent（认知循环）。
2. 外骨骼全量接线（harness.py）：
   - ActionLoopGuard：按工具+参数指纹阻断连续重复撞墙死循环（支持翻页不误杀）；
   - ExecutionContext：记录底层真实物理变更印记（mutated=True）与已读文件集合；
   - VerificationGate：在 finish 交割前核验事实，拦截“空口谎报已完成”。
3. FormatError Few-shot 自愈 + 连续错误熔断 + 每步 .traj.json 轨迹与指标落盘。
4. 内置 CLI 入口支持交互任务与一键 /undo 批次原子回滚。
"""

import json
import time
from pathlib import Path
from typing import Any

from environment import LocalDeskEnvironment
from exceptions import FormatError, Submitted
from harness import ActionLoopGuard, ExecutionContext, VerificationGate
from model_client import LocalModel


class LocalDeskAgent:
    def __init__(
        self,
        model: LocalModel,
        env: LocalDeskEnvironment,
        max_steps: int = 8,
        trajectory_path: Path | str = Path("last_run.traj.json"),
        verbose: bool = True,
    ):
        self.model = model
        self.env = env
        self.max_steps = max_steps
        self.trajectory_path = Path(trajectory_path)
        self.verbose = verbose

        self.messages: list[dict[str, Any]] = []
        self.n_consecutive_format_errors = 0
        self.max_format_errors = 3
        self.last_metrics: dict[str, Any] = {}

    def _log(self, text: str) -> None:
        if self.verbose:
            print(text)

    def run(self, task: str) -> str:
        """主执行循环：启动外骨骼状态机 -> 多轮 step -> 轨迹落盘 -> 返回最终汇报。"""
        guard = ActionLoopGuard()
        ctx = ExecutionContext()
        started_at = time.perf_counter()

        metrics: dict[str, Any] = {
            "task": task,
            "steps": 0,
            "llm_calls": 0,
            "prompt_tokens": 0,
            "completion_tokens": 0,
            "total_tokens": 0,
            "avg_ttft_ms": 0.0,
            "tool_calls_total": 0,
            "tool_calls_valid": 0,
            "format_errors": 0,
            "loop_blocks": 0,
            "gate_rejections": 0,
            "sandbox_blocks": 0,
            "mutations": 0,
            "completed": False,
            "duration_sec": 0.0,
        }
        ttft_samples: list[float] = []

        self.messages = [
            {
                "role": "system",
                "content": (
                    "你是一个高效严谨的本地电脑管家。\n"
                    "你只能通过 tool_calls 调用已注册的受沙箱保护工具。\n"
                    "工作准则：\n"
                    "1. 每次行动前简要阐明意图，绝不编造未执行的磁盘操作；\n"
                    "2. 阅读长文件请使用 line_start/line_count 分页或 keyword 检索；\n"
                    "3. 确认目标全部真实达成后，必须调用 'finish' 工具提交汇报。"
                ),
            },
            {"role": "user", "content": f"任务目标: {task}"},
        ]
        self.n_consecutive_format_errors = 0

        self._log(f"\n🚀 [Agent 任务启动]: {task}\n{'=' * 55}")
        final_result = "任务未在步数内完成"

        while True:
            metrics["steps"] += 1
            step = metrics["steps"]
            if step > self.max_steps:
                metrics["steps"] = self.max_steps
                self._log(f"🛑 [安全熔断] 达到最大步数上限 ({self.max_steps})，强制终止。")
                break

            self._log(f"\n--- 思考轮次 [{step}/{self.max_steps}] ---")
            try:
                self.step(task=task, guard=guard, ctx=ctx, metrics=metrics, ttft_samples=ttft_samples)
                self.n_consecutive_format_errors = 0

            except Submitted as exc:
                self._log(f"\n🎉 [任务达成汇报]:\n{exc.message}\n{'=' * 55}")
                final_result = exc.message
                metrics["completed"] = True
                break

            except FormatError as exc:
                self.n_consecutive_format_errors += 1
                metrics["format_errors"] += 1
                self._log(
                    f"⚠️ [格式报警 {self.n_consecutive_format_errors}/{self.max_format_errors}]: {exc.message}"
                )

                if self.n_consecutive_format_errors >= self.max_format_errors:
                    self._log("🛑 [格式死循环熔断] 连续格式错误超限，安全着陆。")
                    final_result = f"格式错误连续超限，已安全熔断: {exc.message}"
                    break

                healing_feedback = (
                    f"【系统纠偏】: {exc.message}\n"
                    "请务必通过 tool_calls 触发已注册工具并传入合法 JSON 参数，示例：\n"
                    'scan_directory(target_path=".", filter_ext=".md")\n'
                    'read_file(target_path="README.md", line_start=1, line_count=30)\n'
                    'finish(final_answer="已完成任务...")'
                )
                self.messages.append({"role": "user", "content": healing_feedback})

            finally:
                metrics["mutations"] = len(ctx.physical_mutations)
                metrics["duration_sec"] = round(time.perf_counter() - started_at, 4)
                self.last_metrics = dict(metrics)
                self.save_trajectory(metrics=metrics)

        return final_result

    def step(
        self,
        *,
        task: str,
        guard: ActionLoopGuard,
        ctx: ExecutionContext,
        metrics: dict[str, Any],
        ttft_samples: list[float] | None = None,
    ) -> None:
        assistant_msg = self.model.query(self.messages)
        telemetry = getattr(self.model, "last_call_telemetry", None) or {}
        metrics["llm_calls"] += 1
        metrics["prompt_tokens"] += int(telemetry.get("prompt_tokens", 0))
        metrics["completion_tokens"] += int(telemetry.get("completion_tokens", 0))
        metrics["total_tokens"] += int(telemetry.get("total_tokens", 0))
        if ttft_samples is not None and telemetry.get("ttft_ms") is not None:
            ttft_samples.append(float(telemetry["ttft_ms"]))
            metrics["avg_ttft_ms"] = round(sum(ttft_samples) / len(ttft_samples), 2)

        self.messages.append(assistant_msg)

        tool_calls = assistant_msg.get("tool_calls", [])
        for tc in tool_calls:
            metrics["tool_calls_total"] += 1
            fn = tc["function"]
            fn_name = fn.get("name", "")
            raw_args = fn.get("arguments", {})
            tc_id = tc.get("id", f"call_{metrics['tool_calls_total']}")

            try:
                parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args or {})
            except ValueError as exc:
                raise FormatError(f"工具 '{fn_name}' 参数 JSON 非法: {exc}") from exc

            # 1) VerificationGate 事实门禁：拦截 finish 谎报完成
            if fn_name == "finish":
                final_answer = str(parsed_args.get("final_answer", ""))
                gate_ok, gate_msg = VerificationGate.assert_completion(
                    user_query=task,
                    final_answer=final_answer,
                    physical_mutations_count=len(ctx.physical_mutations),
                )
                if not gate_ok:
                    metrics["gate_rejections"] += 1
                    self._log(f"🚫 {gate_msg}")
                    self.messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc_id,
                            "name": fn_name,
                            "content": gate_msg,
                        }
                    )
                    continue
                metrics["tool_calls_valid"] += 1
                raise Submitted(final_answer)

            # 2) ActionLoopGuard 连续撞墙防环器（完整参数签名：允许同文件翻页，拦截死循环重复）
            if not guard.check(fn_name, parsed_args):
                metrics["loop_blocks"] += 1
                loop_msg = (
                    f"[防环器拦截 (ActionLoopGuard)]: 检测到连续重复调用 "
                    f"'{fn_name}({json.dumps(parsed_args, ensure_ascii=False)})'！"
                    "请更换参数、尝试其他工具，或调用 finish 如实汇报。"
                )
                self._log(f"🔁 {loop_msg}")
                self.messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": tc_id,
                        "name": fn_name,
                        "content": loop_msg,
                    }
                )
                continue

            # 3) 记录已读文件提示（不阻断翻页）
            if fn_name == "read_file" and parsed_args.get("target_path"):
                try:
                    full_p = (self.env.root_dir / str(parsed_args["target_path"])).resolve()
                    ctx.is_already_read(str(full_p))
                except Exception:
                    pass

            # 4) 沙箱环境执行并捕获结果
            self._log(f"🔧 [动作执行]: {fn_name} -> 参数: {parsed_args}")
            exec_res = self.env.execute({"name": fn_name, "arguments": parsed_args})

            if exec_res["returncode"] == 0:
                metrics["tool_calls_valid"] += 1
                obs_content = exec_res["output"]
                if exec_res.get("mutated"):
                    ctx.record_mutation(exec_res.get("mutation_desc") or fn_name)
            else:
                obs_content = exec_res["exception_info"]
                if "安全红线拦截" in obs_content or "Vault 安全拦截" in obs_content:
                    metrics["sandbox_blocks"] += 1

            self._log(f"👁️ [环境反馈]:\n{obs_content[:200]}")

            self.messages.append(
                {
                    "role": "tool",
                    "tool_call_id": tc_id,
                    "name": fn_name,
                    "content": obs_content,
                }
            )

    def save_trajectory(self, metrics: dict[str, Any] | None = None) -> None:
        """每步落盘 .traj.json，保留完整对话轨迹与量化指标用于审计和 A/B 评测。"""
        data = {
            "max_steps": self.max_steps,
            "total_messages": len(self.messages),
            "metrics": metrics or self.last_metrics,
            "messages": self.messages,
        }
        self.trajectory_path.parent.mkdir(parents=True, exist_ok=True)
        self.trajectory_path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )


def run_cli() -> None:
    """交互式 CLI：支持自然语言任务与 /undo 一键批次原子回滚。"""
    def _cli_confirm(to_keep: list[str], to_delete: list[str]) -> bool:
        print("\n[Diff Preview] 重复文件清理确认：")
        print(f"  保留原件 ({len(to_keep)}): {[Path(p).name for p in to_keep]}")
        print(f"  待移入回收站 ({len(to_delete)}): {[Path(p).name for p in to_delete]}")
        return input("是否确认移入回收站? (y/n): ").strip().lower() == "y"

    env = LocalDeskEnvironment(confirm_callback=_cli_confirm)
    model = LocalModel(stream=True, on_token=lambda tok: print(tok, end="", flush=True))

    print("=" * 55)
    print("LocalDesk Agent (industrial-upgrade) CLI 已上线")
    print("提示：输入任务指令开始执行；输入 /undo 原子回滚最近批次；输入 q 退出。")
    print("=" * 55)

    while True:
        user_text = input("\n请输入指令 > ").strip()
        if user_text.lower() in {"q", "quit", "exit"}:
            print("Bye!")
            break
        if not user_text:
            continue
        if user_text.lower() in {"/undo", "undo"}:
            ok, msg = env.undo_mgr.undo_last_batch()
            print(f"\n{'✅' if ok else '⚠️'} {msg}")
            continue

        agent = LocalDeskAgent(model=model, env=env)
        agent.run(user_text)


if __name__ == "__main__":
    run_cli()
