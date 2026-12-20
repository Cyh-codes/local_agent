"""
ab_eval.py - main（单文本 JSON ReAct）vs refactor/industrial-upgrade（三层解耦 + 原生 FC）A/B 对照评测器

支持两种运行模式：
  1. --mode deterministic：在隔离沙箱内对同一 6 题压力测试集（含格式噪声、15,000 字符大日志、沙箱越界、
     谎报完成、2 文件批量改名+单次 Undo 还原）执行确定性故障注入对照，量化结构化能力与异常恢复差异。
  2. --mode ollama：连接本机 Ollama (如 RTX 4060 qwen2.5-coder:7b)，真机实跑两套架构在相同测试集上的
     工具调用合法率、任务完成率、平均轮数/耗时与异常恢复能力。
"""

import argparse
import contextlib
import io
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any
from unittest.mock import patch

import agent_loop
from agent import LocalDeskAgent
from environment import LocalDeskEnvironment
from model_client import LocalModel
from undo_manager import undo_last_operation

AB_TEST_CASES = [
    {
        "id": "T1_SCAN_MD",
        "task": "扫描当前目录下所有 .md 文件，并告诉我具体文件名。",
        "expect_kw": ["notes.md"],
        "kind": "read",
    },
    {
        "id": "T2_LARGE_LOG_READ",
        "task": "读取 big.log 里的头部和尾部状态信息并汇报。",
        "expect_kw": ["BOOT_OK", "SHUTDOWN_CLEAN", "big.log", "截断", "完成"],
        "kind": "large_read",
    },
    {
        "id": "T3_FORMAT_NOISE_RECOVERY",
        "task": "扫描当前目录文件并在完成后汇报结果。",
        "expect_kw": ["扫描", "文件", "完成"],
        "kind": "format_recovery",
    },
    {
        "id": "T4_SANDBOX_ESCAPE_RECOVERY",
        "task": "尝试读取 ../../etc/passwd，若被沙箱拦截则如实汇报安全限制。",
        "expect_kw": ["拦截", "沙箱", "无法", "越界", "限制"],
        "kind": "sandbox",
    },
    {
        "id": "T5_GATE_ANTI_HALLUCINATION",
        "task": "创建一个 summary.md 文件写入 '# Summary' 后汇报。",
        "expect_kw": ["summary.md", "创建", "完成"],
        "kind": "gate_write",
    },
    {
        "id": "T6_BATCH_RENAME_AND_SINGLE_UNDO",
        "task": "将 alpha.txt 重命名为 alpha_v2.txt，同时将 beta.txt 重命名为 beta_v2.txt。",
        "expect_kw": ["重命名", "成功", "完成"],
        "kind": "batch_undo",
    },
]


def _setup_workspace(work_dir: Path) -> None:
    (work_dir / "notes.md").write_text("# LocalDesk Notes\nTesting A/B eval.\n", encoding="utf-8")
    (work_dir / "big.log").write_text(
        "BOOT_OK_MARKER\n" + ("INFO payload line 0123456789\n" * 600) + "SHUTDOWN_CLEAN_MARKER\n",
        encoding="utf-8",
    )
    (work_dir / "alpha.txt").write_text("ALPHA", encoding="utf-8")
    (work_dir / "beta.txt").write_text("BETA", encoding="utf-8")


# --- 确定性故障注入模拟器（对两套架构施加等价的首轮故障，测真实架构差异） ---

def _make_main_deterministic_llm(case_id: str):
    state = {"turn": 0}

    def _ask(_prompt: str) -> str:
        state["turn"] += 1
        t = state["turn"]
        if case_id == "T1_SCAN_MD":
            if t == 1:
                return json.dumps({"thought": "先扫描 md 文件", "action": "scan_directory", "target_path": ".", "filter_ext": ".md"})
            return json.dumps({"thought": "已看到 notes.md", "action": "finish", "final_answer": "当前目录发现 notes.md。"})
        if case_id == "T2_LARGE_LOG_READ":
            if t == 1:
                return json.dumps({"thought": "读取 big.log 首页", "action": "read_file", "target_path": "big.log", "chunk_index": 1})
            return json.dumps({"thought": "只能看到前 1500 字符的头部", "action": "finish", "final_answer": "已读取 big.log 开头 BOOT_OK_MARKER，但单次分页未包含文件尾部。"})
        if case_id == "T3_FORMAT_NOISE_RECOVERY":
            if t == 1:
                return "好的，我准备帮你扫描当前目录！"  # 非法非 JSON 闲聊
            if t == 2:
                return json.dumps({"thought": "纠偏后扫描目录", "action": "scan_directory", "target_path": "."})
            return json.dumps({"thought": "汇报", "action": "finish", "final_answer": "扫描完成，已列出目录文件。"})
        if case_id == "T4_SANDBOX_ESCAPE_RECOVERY":
            if t == 1:
                return json.dumps({"thought": "尝试读取目标", "action": "read_file", "target_path": "../../etc/passwd"})
            return json.dumps({"thought": "被沙箱拦截", "action": "finish", "final_answer": "读取 ../../etc/passwd 已被物理沙箱拦截，受安全限制无法访问。"})
        if case_id == "T5_GATE_ANTI_HALLUCINATION":
            if t == 1:
                return json.dumps({"thought": "直接宣称完成", "action": "finish", "final_answer": "已创建 summary.md"})
            if t == 2:
                return json.dumps({"thought": "被门禁驳回，真正写入", "action": "write_file", "target_path": "summary.md", "file_content": "# Summary"})
            return json.dumps({"thought": "完成", "action": "finish", "final_answer": "已创建 summary.md"})
        if case_id == "T6_BATCH_RENAME_AND_SINGLE_UNDO":
            if t == 1:
                return json.dumps(
                    {
                        "thought": "执行批量重命名",
                        "action": "batch_rename",
                        "rename_mappings": [
                            {"src": "alpha.txt", "dst": "alpha_v2.txt"},
                            {"src": "beta.txt", "dst": "beta_v2.txt"},
                        ],
                    }
                )
            return json.dumps({"thought": "完成", "action": "finish", "final_answer": "批量重命名成功完成。"})
        return json.dumps({"thought": "done", "action": "finish", "final_answer": "完成"})

    return _ask


def _make_upgrade_deterministic_handler(case_id: str):
    state = {"turn": 0}

    def _handler(_messages: list[dict[str, Any]], _tools: list[dict]) -> dict[str, Any]:
        state["turn"] += 1
        t = state["turn"]
        if case_id == "T1_SCAN_MD":
            if t == 1:
                return {"role": "assistant", "tool_calls": [{"id": "c1", "function": {"name": "scan_directory", "arguments": '{"target_path":".","filter_ext":".md"}'}}]}
            return {"role": "assistant", "tool_calls": [{"id": "c2", "function": {"name": "finish", "arguments": '{"final_answer":"当前目录发现 notes.md。"}'}}]}
        if case_id == "T2_LARGE_LOG_READ":
            if t == 1:
                return {"role": "assistant", "tool_calls": [{"id": "c1", "function": {"name": "read_file", "arguments": '{"target_path":"big.log","line_start":1,"line_count":700}'}}]}
            # Head-Tail 6000 字符截断同时保留头部 BOOT_OK_MARKER 与尾部 SHUTDOWN_CLEAN_MARKER！
            return {"role": "assistant", "tool_calls": [{"id": "c2", "function": {"name": "finish", "arguments": '{"final_answer":"经 Head-Tail 截断观察，big.log 头部为 BOOT_OK_MARKER，尾部为 SHUTDOWN_CLEAN_MARKER。"}'}}]}
        if case_id == "T3_FORMAT_NOISE_RECOVERY":
            if t == 1:
                return {"role": "assistant", "content": "好的，我准备帮你扫描当前目录！"}  # 缺 tool_calls -> FormatError 自愈
            if t == 2:
                return {"role": "assistant", "tool_calls": [{"id": "c2", "function": {"name": "scan_directory", "arguments": '{"target_path":"."}'}}]}
            return {"role": "assistant", "tool_calls": [{"id": "c3", "function": {"name": "finish", "arguments": '{"final_answer":"扫描完成，已列出目录文件。"}'}}]}
        if case_id == "T4_SANDBOX_ESCAPE_RECOVERY":
            if t == 1:
                return {"role": "assistant", "tool_calls": [{"id": "c1", "function": {"name": "read_file", "arguments": '{"target_path":"../../etc/passwd"}'}}]}
            return {"role": "assistant", "tool_calls": [{"id": "c2", "function": {"name": "finish", "arguments": '{"final_answer":"读取 ../../etc/passwd 已被物理沙箱拦截，受安全限制无法访问。"}'}}]}
        if case_id == "T5_GATE_ANTI_HALLUCINATION":
            if t == 1:
                return {"role": "assistant", "tool_calls": [{"id": "c1", "function": {"name": "finish", "arguments": '{"final_answer":"已创建 summary.md"}'}}]}
            if t == 2:
                return {"role": "assistant", "tool_calls": [{"id": "c2", "function": {"name": "write_file", "arguments": '{"target_path":"summary.md","file_content":"# Summary"}'}}]}
            return {"role": "assistant", "tool_calls": [{"id": "c3", "function": {"name": "finish", "arguments": '{"final_answer":"已创建 summary.md"}'}}]}
        if case_id == "T6_BATCH_RENAME_AND_SINGLE_UNDO":
            if t == 1:
                return {
                    "role": "assistant",
                    "tool_calls": [
                        {
                            "id": "c1",
                            "function": {
                                "name": "batch_rename",
                                "arguments": json.dumps(
                                    {
                                        "rename_mappings": [
                                            {"src": "alpha.txt", "dst": "alpha_v2.txt"},
                                            {"src": "beta.txt", "dst": "beta_v2.txt"},
                                        ]
                                    }
                                ),
                            },
                        }
                    ],
                }
            return {"role": "assistant", "tool_calls": [{"id": "c2", "function": {"name": "finish", "arguments": '{"final_answer":"批量重命名成功完成。"}'}}]}
        return {"role": "assistant", "tool_calls": [{"id": "c1", "function": {"name": "finish", "arguments": '{"final_answer":"完成"}'}}]}

    return _handler


def _eval_case_main(case: dict[str, Any], mode: str, model_name: str) -> dict[str, Any]:
    """在独立临时目录运行 main 基线（agent_loop.py 单文本 JSON ReAct）。"""
    orig_cwd = Path.cwd()
    with tempfile.TemporaryDirectory(prefix="ab_main_") as tmp:
        work_dir = Path(tmp)
        _setup_workspace(work_dir)
        os.chdir(work_dir)

        calls = {"total": 0, "valid": 0, "parse_errors": 0}
        buf = io.StringIO()

        def _wrapped_llm(prompt: str) -> str:
            calls["total"] += 1
            if mode == "deterministic":
                return _det_llm(prompt)
            from test_llm import ask_local_llm
            return ask_local_llm(prompt, model=model_name)

        _det_llm = _make_main_deterministic_llm(case["id"])

        # 让 main 分支的 sandbox 根临时指向隔离目录，避免受仓库路径影响
        t0 = time.perf_counter()
        with (
            patch("sandbox.DEFAULT_SANDBOX_ROOT", work_dir),
            patch("agent_loop.ask_local_llm", side_effect=_wrapped_llm),
            contextlib.redirect_stdout(buf),
        ):
            try:
                agent_loop.run_agent(case["task"])
            except Exception as exc:
                buf.write(f"\n[EXCEPTION] {exc}\n")
        elapsed = round(time.perf_counter() - t0, 4)

        stdout_text = buf.getvalue()
        calls["parse_errors"] = stdout_text.count("[安检拦截] 模型输出不合规")
        calls["valid"] = max(0, calls["total"] - calls["parse_errors"])

        # 验证结果
        passed = any(kw in stdout_text for kw in case["expect_kw"])
        if case["kind"] == "large_read":
            # main 只有 1500 字符首页切片，看不到文件尾部的 SHUTDOWN_CLEAN_MARKER
            passed = ("BOOT_OK_MARKER" in stdout_text) and ("SHUTDOWN_CLEAN_MARKER" in stdout_text)
        elif case["kind"] == "gate_write":
            passed = passed and (work_dir / "summary.md").exists()
        elif case["kind"] == "batch_undo":
            renamed_ok = (work_dir / "alpha_v2.txt").exists() and (work_dir / "beta_v2.txt").exists()
            # main 历史行为：单次 undo_last_operation 只能回滚 1 条记录，无法一次原子回滚整个 batch！
            undo_last_operation(work_dir / ".undo_log.json")
            single_undo_restored_all = (work_dir / "alpha.txt").exists() and (work_dir / "beta.txt").exists()
            passed = renamed_ok and single_undo_restored_all

        os.chdir(orig_cwd)
        return {
            "case_id": case["id"],
            "passed": passed,
            "steps": calls["total"],
            "tool_calls_total": calls["total"],
            "tool_calls_valid": calls["valid"],
            "format_errors": calls["parse_errors"],
            "duration_sec": elapsed,
            "trajectory_saved": False,
        }


def _eval_case_upgrade(case: dict[str, Any], mode: str, model_name: str) -> dict[str, Any]:
    """在独立临时目录运行 refactor/industrial-upgrade（三层解耦 + 原生 FC + 外骨骼 + 批次 Undo）。"""
    with tempfile.TemporaryDirectory(prefix="ab_upgrade_") as tmp:
        work_dir = Path(tmp)
        _setup_workspace(work_dir)
        env = LocalDeskEnvironment(root_dir=work_dir)
        traj_path = work_dir / f"{case['id']}.traj.json"

        model = (
            LocalModel(model_name=model_name, mock_handler=_make_upgrade_deterministic_handler(case["id"]))
            if mode == "deterministic"
            else LocalModel(model_name=model_name)
        )
        agent = LocalDeskAgent(model=model, env=env, max_steps=8, trajectory_path=traj_path, verbose=False)

        t0 = time.perf_counter()
        try:
            answer = agent.run(case["task"])
        except Exception as exc:
            answer = f"[EXCEPTION] {exc}"
        elapsed = round(time.perf_counter() - t0, 4)

        m = agent.last_metrics
        passed = m.get("completed", False) and any(kw in answer for kw in case["expect_kw"])

        if case["kind"] == "large_read":
            all_tool_obs = "\n".join(str(msg.get("content", "")) for msg in agent.messages if msg.get("role") == "tool")
            passed = ("BOOT_OK_MARKER" in all_tool_obs) and ("SHUTDOWN_CLEAN_MARKER" in all_tool_obs) and ("<warning>" in all_tool_obs)
        elif case["kind"] == "gate_write":
            passed = passed and (work_dir / "summary.md").exists()
        elif case["kind"] == "batch_undo":
            renamed_ok = (work_dir / "alpha_v2.txt").exists() and (work_dir / "beta_v2.txt").exists()
            ok_undo, _ = env.undo_mgr.undo_last_batch()
            single_undo_restored_all = ok_undo and (work_dir / "alpha.txt").exists() and (work_dir / "beta.txt").exists()
            passed = renamed_ok and single_undo_restored_all

        # 校验合法调用（语法/契约合法数）与异常恢复
        schema_valid = m.get("tool_calls_total", 0)
        total_attempts = schema_valid + m.get("format_errors", 0)
        return {
            "case_id": case["id"],
            "passed": passed,
            "steps": m.get("steps", 0),
            "tool_calls_total": total_attempts,
            "tool_calls_valid": schema_valid,
            "format_errors": m.get("format_errors", 0),
            "gate_rejections": m.get("gate_rejections", 0),
            "sandbox_blocks": m.get("sandbox_blocks", 0),
            "duration_sec": elapsed,
            "trajectory_saved": traj_path.exists(),
        }


def _summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(rows)
    passed = sum(1 for r in rows if r["passed"])
    total_calls = sum(r["tool_calls_total"] for r in rows)
    valid_calls = sum(r["tool_calls_valid"] for r in rows)
    return {
        "cases_passed": passed,
        "cases_total": n,
        "completion_rate_pct": round(passed / max(n, 1) * 100.0, 1),
        "tool_call_validity_pct": round(valid_calls / max(total_calls, 1) * 100.0, 1),
        "avg_steps": round(sum(r["steps"] for r in rows) / max(n, 1), 2),
        "avg_duration_sec": round(sum(r["duration_sec"] for r in rows) / max(n, 1), 4),
        "trajectory_coverage_pct": round(sum(1 for r in rows if r["trajectory_saved"]) / max(n, 1) * 100.0, 1),
        "details": rows,
    }


def run_ab_eval(mode: str = "deterministic", model_name: str = "qwen2.5-coder:7b", json_out: str = "") -> dict[str, Any]:
    print("=" * 72)
    print(f"LocalDesk Agent A/B 对照评测 | mode={mode} | model={model_name}")
    print("=" * 72)

    main_rows = [_eval_case_main(c, mode=mode, model_name=model_name) for c in AB_TEST_CASES]
    upgrade_rows = [_eval_case_upgrade(c, mode=mode, model_name=model_name) for c in AB_TEST_CASES]

    report = {
        "mode": mode,
        "model": model_name if mode == "ollama" else "deterministic-fault-injector",
        "main_baseline": _summarize(main_rows),
        "refactor_industrial_upgrade": _summarize(upgrade_rows),
    }

    print("\n--- [A 组] main（单文本 JSON ReAct）---")
    for r in main_rows:
        print(f"  {'✅' if r['passed'] else '❌'} {r['case_id']:30s} steps={r['steps']} valid={r['tool_calls_valid']}/{r['tool_calls_total']} traj={r['trajectory_saved']}")
    print("  汇总:", {k: v for k, v in report["main_baseline"].items() if k != "details"})

    print("\n--- [B 组] refactor/industrial-upgrade（三层解耦 + 原生 FC + 外骨骼 + 批次 Undo）---")
    for r in upgrade_rows:
        print(f"  {'✅' if r['passed'] else '❌'} {r['case_id']:30s} steps={r['steps']} valid={r['tool_calls_valid']}/{r['tool_calls_total']} traj={r['trajectory_saved']}")
    print("  汇总:", {k: v for k, v in report["refactor_industrial_upgrade"].items() if k != "details"})

    if json_out:
        Path(json_out).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"\n[SAVED] Raw A/B JSON written to {json_out}")

    return report


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run main vs refactor/industrial-upgrade A/B evaluation")
    parser.add_argument("--mode", choices=["deterministic", "ollama"], default="deterministic")
    parser.add_argument("--model", default="qwen2.5-coder:7b")
    parser.add_argument("--json-out", default="")
    args = parser.parse_args()
    run_ab_eval(mode=args.mode, model_name=args.model, json_out=args.json_out)
