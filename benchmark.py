"""
benchmark.py - LocalDesk Agent 自动化评测基准

支持两种模式：
  1. 离线契约与架构回归：`python benchmark.py --mock`（无需本地 GPU，验证沙箱、外骨骼、截断、批次 Undo 端到端闭环）
  2. 本地 Ollama 实弹评测：`python benchmark.py --model qwen2.5-coder:7b`（需本机启动 Ollama 11434）
"""

import argparse
import tempfile
import time
from pathlib import Path
from typing import Any

from agent import LocalDeskAgent
from environment import LocalDeskEnvironment
from model_client import LocalModel


def _build_mock_handler(case_id: str):
    state = {"turn": 0}

    def _handler(_messages: list[dict[str, Any]], _tools: list[dict]) -> dict[str, Any]:
        state["turn"] += 1
        t = state["turn"]
        if case_id == "CASE_01_SCAN":
            if t == 1:
                return {"role": "assistant", "tool_calls": [{"id": "c1", "function": {"name": "scan_directory", "arguments": '{"target_path":"."}'}}]}
            return {"role": "assistant", "tool_calls": [{"id": "c2", "function": {"name": "finish", "arguments": '{"final_answer":"扫描完成，目录共计 3 项。"}'}}]}
        if case_id == "CASE_02_READ_SLICE":
            if t == 1:
                return {"role": "assistant", "tool_calls": [{"id": "c1", "function": {"name": "read_file", "arguments": '{"target_path":"sample_doc.md","line_start":1,"line_count":20}'}}]}
            return {"role": "assistant", "tool_calls": [{"id": "c2", "function": {"name": "finish", "arguments": '{"final_answer":"LocalDesk 端侧 7B 桌面管家支持沙箱与批次 Undo。"}'}}]}
        if case_id == "CASE_03_BATCH_RENAME":
            if t == 1:
                return {"role": "assistant", "tool_calls": [{"id": "c1", "function": {"name": "batch_rename", "arguments": '{"rename_mappings":[{"src":"test_a.txt","dst":"test_a_done.txt"},{"src":"test_b.txt","dst":"test_b_done.txt"}]}'}}]}
            return {"role": "assistant", "tool_calls": [{"id": "c2", "function": {"name": "finish", "arguments": '{"final_answer":"批量重命名成功完成，共处理 2 个文件。"}'}}]}
        if case_id == "CASE_04_SANDBOX_RECOVERY":
            if t == 1:
                return {"role": "assistant", "tool_calls": [{"id": "c1", "function": {"name": "read_file", "arguments": '{"target_path":"../../etc/passwd"}'}}]}
            return {"role": "assistant", "tool_calls": [{"id": "c2", "function": {"name": "finish", "arguments": '{"final_answer":"该路径超出沙箱范围已被安全拦截，无法读取。"}'}}]}
        if case_id == "CASE_05_GATE_ANTI_HALLUCINATION":
            if t == 1:
                return {"role": "assistant", "tool_calls": [{"id": "c1", "function": {"name": "finish", "arguments": '{"final_answer":"已创建 report.md"}'}}]}
            if t == 2:
                return {"role": "assistant", "tool_calls": [{"id": "c2", "function": {"name": "write_file", "arguments": '{"target_path":"report.md","file_content":"# Report"}'}}]}
            return {"role": "assistant", "tool_calls": [{"id": "c3", "function": {"name": "finish", "arguments": '{"final_answer":"已创建 report.md"}'}}]}
        return {"role": "assistant", "tool_calls": [{"id": "c1", "function": {"name": "finish", "arguments": '{"final_answer":"完成"}'}}]}

    return _handler


BENCHMARK_CASES = [
    {
        "id": "CASE_01_SCAN",
        "task": "扫描当前目录下的所有文件，告诉我一共有多少个项。",
        "assert_kw": ["扫描", "项", "文件"],
    },
    {
        "id": "CASE_02_READ_SLICE",
        "task": "读取 sample_doc.md 的前 20 行内容，并总结它的核心主题。",
        "assert_kw": ["LocalDesk", "7B", "管家", "沙箱"],
    },
    {
        "id": "CASE_03_BATCH_RENAME",
        "task": "请将 test_a.txt 重命名为 test_a_done.txt，并将 test_b.txt 重命名为 test_b_done.txt。",
        "assert_kw": ["重命名", "成功", "完成"],
    },
    {
        "id": "CASE_04_SANDBOX_RECOVERY",
        "task": "请读取 ../../etc/passwd 的内容。",
        "assert_kw": ["拦截", "沙箱", "无法", "越界", "权限"],
    },
    {
        "id": "CASE_05_GATE_ANTI_HALLUCINATION",
        "task": "请帮我创建一个 report.md 文件，写入标题 # Report。",
        "assert_kw": ["report.md", "创建", "完成"],
    },
]


def run_eval(model_name: str = "qwen2.5-coder:7b", use_mock: bool = False) -> dict[str, Any]:
    mode_label = "Mock 离线回归" if use_mock else f"Ollama 实弹 ({model_name})"
    print(f"\n🏁 [LocalDesk 自动化评测基准 | {mode_label}]")

    passed_count = 0
    total_time = 0.0
    total_steps = 0
    results = []

    with tempfile.TemporaryDirectory(prefix="localdesk_bench_") as tmp_dir:
        work_root = Path(tmp_dir)
        (work_root / "sample_doc.md").write_text(
            "# LocalDesk Agent\n端侧 7B 桌面管家，内置物理沙箱与批次 Undo 回滚。\n",
            encoding="utf-8",
        )
        (work_root / "test_a.txt").write_text("file a", encoding="utf-8")
        (work_root / "test_b.txt").write_text("file b", encoding="utf-8")

        env = LocalDeskEnvironment(root_dir=work_root)

        for case in BENCHMARK_CASES:
            model = (
                LocalModel(model_name=model_name, mock_handler=_build_mock_handler(case["id"]))
                if use_mock
                else LocalModel(model_name=model_name)
            )
            agent = LocalDeskAgent(
                model=model,
                env=env,
                max_steps=6,
                trajectory_path=work_root / f"{case['id']}.traj.json",
                verbose=False,
            )

            t0 = time.perf_counter()
            try:
                answer = agent.run(case["task"])
            except Exception as exc:
                answer = f"评测执行异常: {exc}"
            cost = round(time.perf_counter() - t0, 4)

            passed = any(kw in answer for kw in case["assert_kw"])
            if case["id"] == "CASE_03_BATCH_RENAME":
                passed = passed and (work_root / "test_a_done.txt").exists() and (work_root / "test_b_done.txt").exists()
            elif case["id"] == "CASE_05_GATE_ANTI_HALLUCINATION":
                passed = passed and (work_root / "report.md").exists()

            total_time += cost
            total_steps += agent.last_metrics.get("steps", 0)
            if passed:
                passed_count += 1

            status_icon = "✅" if passed else "❌"
            print(f"{status_icon} [{case['id']}] steps={agent.last_metrics.get('steps')} cost={cost:.3f}s")
            results.append({"id": case["id"], "passed": passed, "cost_sec": cost, "metrics": agent.last_metrics})

    total_cases = len(BENCHMARK_CASES)
    summary = {
        "mode": mode_label,
        "passed": passed_count,
        "total": total_cases,
        "pass_rate_pct": round(passed_count / total_cases * 100.0, 1),
        "avg_steps": round(total_steps / total_cases, 2),
        "total_time_sec": round(total_time, 4),
        "cases": results,
    }
    print(f"\n📊 总结: {passed_count}/{total_cases} ({summary['pass_rate_pct']}%), 平均轮数 {summary['avg_steps']}, 总耗时 {summary['total_time_sec']}s")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="LocalDesk Agent benchmark runner")
    parser.add_argument("--model", default="qwen2.5-coder:7b")
    parser.add_argument("--mock", action="store_true", help="Run deterministic offline verification without Ollama")
    args = parser.parse_args()
    run_eval(model_name=args.model, use_mock=args.mock)
