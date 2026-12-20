"""
LocalDesk Agent (refactor/industrial-upgrade) 全量自动化回归测试套件。

覆盖 6 大核心维度：
1. Pydantic / Function Calling 契约拦截与格式纠偏
2. 沙箱路径穿越与敏感资产黑名单（全工具覆覆盖 + Obsidian Vault 沙箱）
3. 8KB 流式 SHA-256 查重与解耦 input() 的 dry_run / confirm_callback 清理
4. Windows 跨盘符移动兼容 (shutil.move) 与 2PC 批量预检
5. batch_id 批次原子 Undo 回滚 + 三道安检 + CLI / Streamlit 共享状态校验
6. harness 外骨骼（ActionLoopGuard / VerificationGate / Head-Tail 6000 截断 / .traj.json）与 model_client 重试/流式
"""

import errno
import hashlib
import json
import shutil
from pathlib import Path
from unittest.mock import MagicMock

import pytest
import requests

from agent import LocalDeskAgent
from environment import LocalDeskEnvironment
from exceptions import FormatError
from file_tools import (
    batch_rename_files,
    calculate_sha256,
    find_duplicate_files,
    preview_and_clean_duplicates,
    safe_rename_file,
)
from model_client import LocalModel
from obsidian_tools import sync_daily_til_to_vault, validate_vault_path
from sandbox import SandboxViolationError, SensitivePathError
from schema import ToolCallDecision
from undo_manager import UndoManager


# --- 1. Pydantic 与原生 Function Calling 契约拦截 ---

def test_01_pydantic_schema_blocks_hallucinated_destructive_actions():
    for bad_action in ("destroy_computer", "delete_all", "format_disk", "run_bash"):
        raw = json.dumps({"thought": "test", "action": bad_action, "target_path": "."})
        with pytest.raises(Exception):
            ToolCallDecision.model_validate_json(raw)


def test_02_model_client_validates_tool_calls_contract():
    # 空 tool_calls（闲聊不调工具）-> FormatError
    m_empty = LocalModel(mock_handler=lambda _msgs, _tools: {"role": "assistant", "content": "好的我看看"})
    with pytest.raises(FormatError):
        m_empty.query([{"role": "user", "content": "hi"}])

    # 非法 JSON 参数 -> FormatError
    m_bad_json = LocalModel(
        mock_handler=lambda _msgs, _tools: {
            "role": "assistant",
            "tool_calls": [{"id": "c1", "function": {"name": "read_file", "arguments": "{bad_json"}}],
        }
    )
    with pytest.raises(FormatError):
        m_bad_json.query([{"role": "user", "content": "hi"}])

    # 非 dict 参数 -> FormatError
    m_list_args = LocalModel(
        mock_handler=lambda _msgs, _tools: {
            "role": "assistant",
            "tool_calls": [{"id": "c1", "function": {"name": "read_file", "arguments": "[1, 2]"}}],
        }
    )
    with pytest.raises(FormatError):
        m_list_args.query([{"role": "user", "content": "hi"}])


def test_03_environment_rejects_unknown_tool():
    env = LocalDeskEnvironment()
    res = env.execute({"name": "run_shell_command", "arguments": {"cmd": "rm -rf /"}})
    assert res["returncode"] == 1
    assert "未知工具" in res["exception_info"]
    assert res["mutated"] is False


# --- 2. 纵深沙箱路径穿越与敏感资产黑名单（全工具） ---

def test_04_sandbox_blocks_traversal_and_sensitive_assets_across_all_tools(tmp_path: Path):
    (tmp_path / "safe.txt").write_text("hello", encoding="utf-8")
    (tmp_path / ".env").write_text("SECRET=1", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git" / "config").write_text("[core]", encoding="utf-8")

    env = LocalDeskEnvironment(root_dir=tmp_path)

    # 路径穿越拦截
    for tool_call in (
        {"name": "scan_directory", "arguments": {"target_path": "../../"}},
        {"name": "read_file", "arguments": {"target_path": "../../../etc/passwd"}},
        {"name": "write_file", "arguments": {"target_path": "../escape.txt", "file_content": "x"}},
        {"name": "rename_file", "arguments": {"target_path": "safe.txt", "dst_path": "../escape.txt"}},
        {"name": "batch_rename", "arguments": {"rename_mappings": [{"src": "safe.txt", "dst": "../escape.txt"}]}},
        {"name": "find_duplicates", "arguments": {"target_path": "../../"}},
        {"name": "clean_duplicates", "arguments": {"target_path": "../../", "dry_run": True}},
        {"name": "generate_git_report", "arguments": {"target_path": "../../"}},
    ):
        res = env.execute(tool_call)
        assert res["returncode"] == 1, f"Expected block for {tool_call}"
        assert "SandboxViolationError" in res["exception_info"]

    # 敏感目录/核心文件/高危脚本后缀拦截
    for tool_call in (
        {"name": "read_file", "arguments": {"target_path": ".env"}},
        {"name": "read_file", "arguments": {"target_path": ".git/config"}},
        {"name": "write_file", "arguments": {"target_path": ".undo_log.json", "file_content": "[]"}},
        {"name": "write_file", "arguments": {"target_path": "evil.ps1", "file_content": "del *"}},
        {"name": "rename_file", "arguments": {"target_path": "safe.txt", "dst_path": "payload.bat"}},
    ):
        res = env.execute(tool_call)
        assert res["returncode"] == 1, f"Expected sensitive block for {tool_call}"
        assert "SensitivePathError" in res["exception_info"]


def test_05_obsidian_vault_sandbox_uses_env_and_blocks_escape(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    vault_dir = tmp_path / "my_vault"
    vault_dir.mkdir()
    monkeypatch.setenv("OBSIDIAN_VAULT_ROOT", str(vault_dir))

    with pytest.raises(SandboxViolationError):
        validate_vault_path("../../outside.md")

    with pytest.raises(SensitivePathError):
        validate_vault_path(".obsidian/app.json")

    ok, msg = sync_daily_til_to_vault("- 今日完成沙箱接线", date_str="2026-12-20")
    assert ok is True
    assert "Daily_Report_2026-12-20.md" in msg

    note = vault_dir / "Daily_Reports" / "Daily_Report_2026-12-20.md"
    assert note.exists()
    content1 = note.read_text(encoding="utf-8")
    assert "source: Local-Agent" in content1

    # 二次同步为无损追加，不覆写原内容
    ok2, _ = sync_daily_til_to_vault("- 下午补齐 A/B 评测", date_str="2026-12-20")
    assert ok2 is True
    content2 = note.read_text(encoding="utf-8")
    assert "今日完成沙箱接线" in content2
    assert "下午补齐 A/B 评测" in content2


# --- 3. 流式 SHA-256 查重与解耦 input() 的清理逻辑 ---

def test_06_streaming_sha256_and_decoupled_duplicate_cleanup(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    payload = b"LocalDesk-Chunked-Hash-Test-" * 4096  # ~112KB，跨多个 8KB 分块
    f1 = tmp_path / "a_orig.bin"
    f2 = tmp_path / "b_copy.bin"
    f3 = tmp_path / "c_unique.bin"
    f1.write_bytes(payload)
    f2.write_bytes(payload)
    f3.write_bytes(b"unique-content")

    expected_sha = hashlib.sha256(payload).hexdigest()
    assert calculate_sha256(f1) == expected_sha

    dups = find_duplicate_files(".", sandbox_root=tmp_path)
    assert expected_sha in dups
    assert len(dups[expected_sha]) == 2

    # 禁止意外触发终端 input()
    monkeypatch.setattr("builtins.input", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("input() must not be called!")))

    # 模拟 send2trash 移入回收站（测试中改为物理删除，不污染宿主回收站）
    trashed: list[str] = []
    monkeypatch.setattr("file_tools.send2trash", lambda p: (trashed.append(p), Path(p).unlink()))

    # 1) dry_run=True：不删任何文件，不调 input()
    env = LocalDeskEnvironment(root_dir=tmp_path)
    dry_res = env.execute({"name": "clean_duplicates", "arguments": {"target_path": ".", "dry_run": True}})
    assert dry_res["returncode"] == 0
    assert "Dry-Run" in dry_res["output"]
    assert f1.exists() and f2.exists() and not trashed

    # 2) confirm_callback 返回 False：拒绝删除
    env_reject = LocalDeskEnvironment(root_dir=tmp_path, confirm_callback=lambda _k, _d: False)
    rej_res = env_reject.execute({"name": "clean_duplicates", "arguments": {"target_path": ".", "dry_run": False}})
    assert rej_res["returncode"] == 0
    assert rej_res["mutated"] is False
    assert f2.exists()

    # 3) confirm_callback 返回 True：精准保留原件 a_orig.bin，移走副本 b_copy.bin
    env_approve = LocalDeskEnvironment(root_dir=tmp_path, confirm_callback=lambda _k, _d: True)
    ok_res = env_approve.execute({"name": "clean_duplicates", "arguments": {"target_path": ".", "dry_run": False}})
    assert ok_res["returncode"] == 0
    assert ok_res["mutated"] is True
    assert f1.exists() and not f2.exists()
    assert len(trashed) == 1

    # 4) file_tools.preview_and_clean_duplicates 直接使用 dry_run 也不阻塞
    assert preview_and_clean_duplicates(dups, dry_run=True) == 0


# --- 4. Windows 跨盘符移动兼容 (shutil.move) ---

def test_07_cross_drive_move_uses_shutil_move_not_path_rename(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """模拟 Windows 跨盘符场景（Path.rename 抛 EXDEV），验证底层 shutil.move 正常完成重命名与移动。"""
    src1 = tmp_path / "invoice_1.txt"
    src2 = tmp_path / "invoice_2.txt"
    src1.write_text("inv1", encoding="utf-8")
    src2.write_text("inv2", encoding="utf-8")

    # 故意破坏 Path.rename 模拟 Windows [WinError 17] / Linux EXDEV
    def _fail_rename(self, target):
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    monkeypatch.setattr(Path, "rename", _fail_rename)

    move_calls: list[tuple[str, str]] = []
    real_move = shutil.move

    def _spy_move(src, dst, *args, **kwargs):
        move_calls.append((str(src), str(dst)))
        # 用 copy2 + unlink 模拟跨卷真实搬移路径
        shutil.copy2(src, dst)
        Path(src).unlink()
        return dst

    monkeypatch.setattr("file_tools.shutil.move", _spy_move)
    monkeypatch.setattr("environment.shutil.move", _spy_move)

    log_file = tmp_path / ".undo_log.json"
    ok, _ = safe_rename_file("invoice_1.txt", "archive/invoice_1.txt", sandbox_root=tmp_path, log_path=log_file)
    assert ok is True
    assert (tmp_path / "archive" / "invoice_1.txt").exists()

    env = LocalDeskEnvironment(root_dir=tmp_path, undo_log_path=log_file)
    res = env.execute(
        {
            "name": "batch_rename",
            "arguments": {"rename_mappings": [{"src": "invoice_2.txt", "dst": "archive/invoice_2.txt"}]},
        }
    )
    assert res["returncode"] == 0
    assert (tmp_path / "archive" / "invoice_2.txt").exists()
    assert len(move_calls) == 2
    assert real_move is not None


# --- 5. batch_id 批次原子 Undo 回滚 + 三道安检 + 2PC 预检 ---

def test_08_batch_rename_2pc_and_atomic_batch_undo_with_three_safety_checks(tmp_path: Path):
    (tmp_path / "a.txt").write_text("A", encoding="utf-8")
    (tmp_path / "b.txt").write_text("B", encoding="utf-8")
    (tmp_path / "existing.txt").write_text("LOCKED", encoding="utf-8")

    env = LocalDeskEnvironment(root_dir=tmp_path)

    # 1) 2PC 预检 All-or-Nothing：第 2 项目标冲突时，第 1 项也 0 变更
    conflict_res = env.execute(
        {
            "name": "batch_rename",
            "arguments": {
                "rename_mappings": [
                    {"src": "a.txt", "dst": "a_new.txt"},
                    {"src": "b.txt", "dst": "existing.txt"},
                ]
            },
        }
    )
    assert conflict_res["returncode"] == 0
    assert conflict_res["mutated"] is False
    assert "0 变更" in conflict_res["output"]
    assert (tmp_path / "a.txt").exists() and not (tmp_path / "a_new.txt").exists()

    # 2) 合法批量重命名入子目录（共享 1 个 batch_id）
    ok_res = env.execute(
        {
            "name": "batch_rename",
            "arguments": {
                "rename_mappings": [
                    {"src": "a.txt", "dst": "moved/a_done.txt"},
                    {"src": "b.txt", "dst": "moved/b_done.txt"},
                ]
            },
        }
    )
    assert ok_res["returncode"] == 0 and ok_res["mutated"] is True
    assert len(env.undo_mgr.list_committed_batches()) == 1

    # 3) 安检 B（原路径同名碰撞防静默覆写）：在原位置新建同名 a.txt，撤销时应拦截 a.txt、不覆写，且不错误翻转为 rolled_back
    (tmp_path / "a.txt").write_text("NEW_USER_FILE", encoding="utf-8")
    partial_ok, partial_msg = env.undo_mgr.undo_last_batch()
    assert partial_ok is False
    assert "碰撞拦截" in partial_msg
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "NEW_USER_FILE"
    assert (tmp_path / "b.txt").read_text(encoding="utf-8") == "B"  # b.txt 成功复原

    # 移除新冲突文件后，再次撤销即可把残留的 a.txt 也干净复原
    (tmp_path / "a.txt").unlink()
    final_ok, final_msg = env.undo_mgr.undo_last_batch()
    assert final_ok is True
    assert (tmp_path / "a.txt").read_text(encoding="utf-8") == "A"

    # 4) 安检 A（空栈防护）：无剩余可撤销批次时返回 False
    empty_ok, empty_msg = env.undo_mgr.undo_last_batch()
    assert empty_ok is False
    assert "没有可撤销" in empty_msg


def test_09_write_file_create_and_overwrite_snapshot_undo(tmp_path: Path):
    env = LocalDeskEnvironment(root_dir=tmp_path)

    # 1) 新建文件 -> 撤销后物理删除
    r1 = env.execute({"name": "write_file", "arguments": {"target_path": "draft.md", "file_content": "v1"}})
    assert r1["returncode"] == 0 and r1["mutated"] is True
    assert (tmp_path / "draft.md").read_text(encoding="utf-8") == "v1"

    # 2) 覆盖写入 -> 自动快照；撤销一次恢复 v1，再撤销一次删除新建文件
    r2 = env.execute({"name": "write_file", "arguments": {"target_path": "draft.md", "file_content": "v2"}})
    assert r2["returncode"] == 0 and r2["mutated"] is True
    assert (tmp_path / "draft.md").read_text(encoding="utf-8") == "v2"

    ok_restore, _ = env.undo_mgr.undo_last_batch()
    assert ok_restore is True
    assert (tmp_path / "draft.md").read_text(encoding="utf-8") == "v1"

    ok_del, _ = env.undo_mgr.undo_last_batch()
    assert ok_del is True
    assert not (tmp_path / "draft.md").exists()


# --- 6. harness 外骨骼接入 agent.py + Head-Tail 截断 + .traj.json ---

def test_10_action_loop_guard_blocks_repeats_but_allows_paging(tmp_path: Path):
    big_file = tmp_path / "notes.txt"
    big_file.write_text("\n".join(f"line {i}" for i in range(1, 150)), encoding="utf-8")

    env = LocalDeskEnvironment(root_dir=tmp_path)
    turn = {"n": 0}

    def _mock_model(_messages, _tools):
        turn["n"] += 1
        if turn["n"] == 1:
            return {
                "role": "assistant",
                "tool_calls": [{"id": "c1", "function": {"name": "read_file", "arguments": '{"target_path":"notes.txt","line_start":1,"line_count":20}'}}],
            }
        if turn["n"] == 2:
            # 翻页到 21 行：参数变化，必须放行！
            return {
                "role": "assistant",
                "tool_calls": [{"id": "c2", "function": {"name": "read_file", "arguments": '{"target_path":"notes.txt","line_start":21,"line_count":20}'}}],
            }
        if turn["n"] == 3:
            # 连续重复一模一样的调用：必须被 ActionLoopGuard 拦截！
            return {
                "role": "assistant",
                "tool_calls": [{"id": "c3", "function": {"name": "read_file", "arguments": '{"target_path":"notes.txt","line_start":21,"line_count":20}'}}],
            }
        return {
            "role": "assistant",
            "tool_calls": [{"id": "c4", "function": {"name": "finish", "arguments": '{"final_answer":"已分页阅读完毕"}'}}],
        }

    traj = tmp_path / "run.traj.json"
    agent = LocalDeskAgent(model=LocalModel(mock_handler=_mock_model), env=env, trajectory_path=traj, verbose=False)
    result = agent.run("读取 notes.txt 的前 40 行")

    assert result == "已分页阅读完毕"
    assert agent.last_metrics["loop_blocks"] == 1
    assert agent.last_metrics["completed"] is True
    assert traj.exists()
    traj_data = json.loads(traj.read_text(encoding="utf-8"))
    assert traj_data["metrics"]["loop_blocks"] == 1


def test_11_verification_gate_rejects_hallucinated_completion_then_allows_real_write(tmp_path: Path):
    env = LocalDeskEnvironment(root_dir=tmp_path)
    turn = {"n": 0}

    def _mock_model(messages, _tools):
        turn["n"] += 1
        if turn["n"] == 1:
            # 没调任何写工具，直接谎报已完成创建！
            return {
                "role": "assistant",
                "tool_calls": [{"id": "c1", "function": {"name": "finish", "arguments": '{"final_answer":"已创建 summary.md"}'}}],
            }
        if turn["n"] == 2:
            # 收到门禁驳回后，乖乖调用 write_file 真正落盘
            assert any("安全门禁驳回" in str(m.get("content", "")) for m in messages)
            return {
                "role": "assistant",
                "tool_calls": [{"id": "c2", "function": {"name": "write_file", "arguments": '{"target_path":"summary.md","file_content":"# Real Summary"}'}}],
            }
        return {
            "role": "assistant",
            "tool_calls": [{"id": "c3", "function": {"name": "finish", "arguments": '{"final_answer":"已创建 summary.md"}'}}],
        }

    agent = LocalDeskAgent(
        model=LocalModel(mock_handler=_mock_model),
        env=env,
        trajectory_path=tmp_path / "gate.traj.json",
        verbose=False,
    )
    ans = agent.run("请帮我创建一个 summary.md 文件")
    assert ans == "已创建 summary.md"
    assert agent.last_metrics["gate_rejections"] == 1
    assert agent.last_metrics["mutations"] == 1
    assert (tmp_path / "summary.md").read_text(encoding="utf-8") == "# Real Summary"


def test_12_head_tail_6000_truncation_and_format_error_self_healing(tmp_path: Path):
    huge = tmp_path / "huge.log"
    huge.write_text("HEADER_START\n" + ("X" * 14000) + "\nFOOTER_END\n", encoding="utf-8")

    env = LocalDeskEnvironment(root_dir=tmp_path, max_output_chars=6000)
    res = env.execute({"name": "read_file", "arguments": {"target_path": "huge.log", "line_start": 1, "line_count": 20}})
    assert res["returncode"] == 0
    assert "<warning>" in res["output"]
    assert "HEADER_START" in res["output"]
    assert "FOOTER_END" in res["output"]
    assert len(res["output"]) < 6500

    # FormatError 自愈：第 1 轮返回纯文本，第 2 轮根据纠偏范例正确调用 finish
    turn = {"n": 0}

    def _heal_mock(_msgs, _tools):
        turn["n"] += 1
        if turn["n"] == 1:
            return {"role": "assistant", "content": "忘记调用工具了"}
        return {
            "role": "assistant",
            "tool_calls": [{"id": "c2", "function": {"name": "finish", "arguments": '{"final_answer":"纠偏成功"}'}}],
        }

    agent = LocalDeskAgent(
        model=LocalModel(mock_handler=_heal_mock),
        env=env,
        trajectory_path=tmp_path / "heal.traj.json",
        verbose=False,
    )
    assert agent.run("测试自愈") == "纠偏成功"
    assert agent.last_metrics["format_errors"] == 1
    assert agent.last_metrics["completed"] is True


# --- 7. model_client.py 超时重试与流式解析 ---

def test_13_model_client_retry_on_timeout_and_streaming_tool_call_reassembly(monkeypatch: pytest.MonkeyPatch):
    # 1) 瞬态超时后重试成功
    attempts = {"count": 0}

    def _fake_post_retry(*args, **kwargs):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise requests.Timeout("simulated read timeout")
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status.return_value = None
        resp.json.return_value = {
            "choices": [
                {
                    "message": {
                        "role": "assistant",
                        "content": "",
                        "tool_calls": [{"id": "c1", "function": {"name": "finish", "arguments": '{"final_answer":"ok"}'}}],
                    }
                }
            ]
        }
        return resp

    monkeypatch.setattr("model_client.requests.post", _fake_post_retry)
    client = LocalModel(max_retries=2, retry_backoff=0.01)
    msg = client.query([{"role": "user", "content": "ping"}])
    assert attempts["count"] == 2
    assert msg["tool_calls"][0]["function"]["name"] == "finish"

    # 2) 流式 SSE 逐块吐字 + tool_calls 分片重组
    tokens: list[str] = []

    def _fake_post_stream(*args, **kwargs):
        resp = MagicMock()
        resp.status_code = 200
        resp.raise_for_status.return_value = None
        sse_lines = [
            'data: {"choices":[{"delta":{"content":"思考中..."}}]}',
            'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"id":"call_s1","function":{"name":"scan_dir","arguments":"{\\"target"}}]}}]}',
            'data: {"choices":[{"delta":{"tool_calls":[{"index":0,"function":{"name":"ectory","arguments":"_path\\": \\".\\"}"}}]}}]}',
            "data: [DONE]",
        ]
        resp.iter_lines.return_value = iter(sse_lines)
        return resp

    monkeypatch.setattr("model_client.requests.post", _fake_post_stream)
    stream_client = LocalModel(stream=True, on_token=tokens.append, max_retries=0)
    streamed_msg = stream_client.query([{"role": "user", "content": "scan"}])
    assert tokens == ["思考中..."]
    assert streamed_msg["tool_calls"][0]["function"]["name"] == "scan_directory"
    assert json.loads(streamed_msg["tool_calls"][0]["function"]["arguments"]) == {"target_path": "."}


def test_14_undo_manager_shared_between_cli_and_streamlit_app(tmp_path: Path):
    """验证 CLI 与 Streamlit 侧边栏共享同一份 .undo_log.json 账本且可跨实例原子还原。"""
    log_path = tmp_path / ".undo_log.json"
    (tmp_path / "doc1.md").write_text("d1", encoding="utf-8")
    (tmp_path / "doc2.md").write_text("d2", encoding="utf-8")

    # 模拟 Agent / CLI 执行批量重命名
    env = LocalDeskEnvironment(root_dir=tmp_path, undo_log_path=log_path)
    env.execute(
        {
            "name": "batch_rename",
            "arguments": {
                "rename_mappings": [
                    {"src": "doc1.md", "dst": "doc1_v2.md"},
                    {"src": "doc2.md", "dst": "doc2_v2.md"},
                ]
            },
        }
    )

    # 模拟 Streamlit 侧边栏独立的 UndoManager 读取同一账本执行一键撤销
    sidebar_undo = UndoManager(log_path=log_path)
    assert len(sidebar_undo.list_committed_batches()) == 1
    ok, _ = sidebar_undo.undo_last_batch()
    assert ok is True
    assert (tmp_path / "doc1.md").exists() and (tmp_path / "doc2.md").exists()
    assert not (tmp_path / "doc1_v2.md").exists()


def test_15_streamlit_app_renders_and_undo_button_triggers():
    """验证 Streamlit 双栏面板可正常初始化并在点击侧边栏 Undo 按钮时触发三道安检反馈。"""
    from streamlit.testing.v1 import AppTest

    app_file = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(str(app_file)).run()
    assert not at.exception
    at.sidebar.button[0].click().run()
    assert not at.exception
    assert any("没有可撤销" in w.value or "撤销" in w.value for w in at.sidebar.warning)


# --- 8. 标准 MCP Server (JSON-RPC 2.0) 与 Token/TTFT 可观测性 ---

def test_16_mcp_server_initialize_list_and_call_tools_with_sandbox(tmp_path: Path):
    """验证标准 MCP 握手、tools/list 动态导出与 tools/call 全量继承物理沙箱和批次 Undo。"""
    from mcp_server import LocalDeskMCPServer

    (tmp_path / "readme_demo.md").write_text("# MCP Demo", encoding="utf-8")
    env = LocalDeskEnvironment(root_dir=tmp_path)
    server = LocalDeskMCPServer(env=env)

    # 1) initialize 握手
    init_resp = server.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert init_resp["result"]["protocolVersion"] == "2024-11-05"
    assert "tools" in init_resp["result"]["capabilities"]

    # 2) notifications/initialized 不回包
    assert server.handle_request({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None

    # 3) tools/list 导出全部受沙箱工具，且排除 Agent 内部 finish 工具
    list_resp = server.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    tool_names = {t["name"] for t in list_resp["result"]["tools"]}
    assert {"scan_directory", "read_file", "write_file", "batch_rename", "undo"}.issubset(tool_names)
    assert "finish" not in tool_names

    # 4) tools/call 正常执行与沙箱拦截双验证
    ok_call = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "scan_directory", "arguments": {"target_path": "."}},
        }
    )
    assert ok_call["result"]["isError"] is False
    assert "readme_demo.md" in ok_call["result"]["content"][0]["text"]

    blocked_call = server.handle_request(
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "read_file", "arguments": {"target_path": "../../etc/passwd"}},
        }
    )
    assert blocked_call["result"]["isError"] is True
    assert "SandboxViolationError" in blocked_call["result"]["content"][0]["text"]


def test_17_mcp_server_stdio_roundtrip_and_unknown_method_error(tmp_path: Path):
    """验证 MCP stdio 行级 JSON-RPC 通信及未知方法 -32601 错误码。"""
    import io
    from mcp_server import LocalDeskMCPServer

    server = LocalDeskMCPServer(env=LocalDeskEnvironment(root_dir=tmp_path))
    stdin_buf = io.StringIO(
        json.dumps({"jsonrpc": "2.0", "id": 10, "method": "ping"}) + "\n"
        + json.dumps({"jsonrpc": "2.0", "id": 11, "method": "unknown/method"}) + "\n"
    )
    stdout_buf = io.StringIO()
    server.serve_stdio(stdin=stdin_buf, stdout=stdout_buf)

    lines = [json.loads(l) for l in stdout_buf.getvalue().strip().splitlines()]
    assert len(lines) == 2
    assert lines[0]["id"] == 10 and lines[0]["result"] == {}
    assert lines[1]["id"] == 11 and lines[1]["error"]["code"] == -32601


def test_18_token_usage_and_ttft_observability_in_trajectory(tmp_path: Path):
    """验证模型 Token 消耗（prompt/completion/total）与平均首字延迟（avg_ttft_ms）完整落盘至 .traj.json。"""
    env = LocalDeskEnvironment(root_dir=tmp_path)
    turn = {"n": 0}

    def _mock_with_usage(_msgs, _tools):
        turn["n"] += 1
        if turn["n"] == 1:
            return {
                "role": "assistant",
                "tool_calls": [{"id": "c1", "function": {"name": "scan_directory", "arguments": '{"target_path":"."}'}}],
                "usage": {"prompt_tokens": 220, "completion_tokens": 30, "total_tokens": 250},
            }
        return {
            "role": "assistant",
            "tool_calls": [{"id": "c2", "function": {"name": "finish", "arguments": '{"final_answer":"ok"}'}}],
            "usage": {"prompt_tokens": 310, "completion_tokens": 40, "total_tokens": 350},
        }

    traj = tmp_path / "telemetry.traj.json"
    agent = LocalDeskAgent(model=LocalModel(mock_handler=_mock_with_usage), env=env, trajectory_path=traj, verbose=False)
    assert agent.run("扫描目录") == "ok"

    saved = json.loads(traj.read_text(encoding="utf-8"))
    m = saved["metrics"]
    assert m["llm_calls"] == 2
    assert m["prompt_tokens"] == 530
    assert m["completion_tokens"] == 70
    assert m["total_tokens"] == 600
    assert m["avg_ttft_ms"] >= 0.0


def test_19_content_json_fallback_and_plain_text_still_rejected():
    """验证 Ollama qwen2.5-coder:7b 将 tool_call 写入 content JSON 时的白名单兼容解析，同时保持纯文本/未知工具严格拦截。"""
    import pytest
    from exceptions import FormatError

    # 1. 合法白名单工具 JSON（裸文本）
    model = LocalModel(
        mock_handler=lambda _m, _t: {
            "role": "assistant",
            "content": '{"name": "scan_directory", "arguments": {"target_path": ".", "filter_ext": ".md"}}',
        }
    )
    msg = model.query([{"role": "user", "content": "scan"}])
    assert msg["tool_calls"][0]["function"]["name"] == "scan_directory"
    assert json.loads(msg["tool_calls"][0]["function"]["arguments"]) == {"target_path": ".", "filter_ext": ".md"}
    assert model.last_call_telemetry["fc_fallback"] == "content_json"

    # 2. Markdown 代码块包裹的合法工具 JSON
    fenced_model = LocalModel(
        mock_handler=lambda _m, _t: {
            "role": "assistant",
            "content": '```json\n{"name": "finish", "arguments": {"final_answer": "done"}}\n```',
        }
    )
    fenced_msg = fenced_model.query([{"role": "user", "content": "done"}])
    assert fenced_msg["tool_calls"][0]["function"]["name"] == "finish"

    # 3. 未知工具名与纯文本闲聊仍必须触发 FormatError
    for bad_content in (
        "好的，我马上帮你处理！",
        '{"name": "delete_everything", "arguments": {}}',
        '{"name": "scan_directory", "arguments": ["bad_list"]}',
    ):
        bad_model = LocalModel(mock_handler=lambda _m, _t, c=bad_content: {"role": "assistant", "content": c})
        with pytest.raises(FormatError):
            bad_model.query([{"role": "user", "content": "bad"}])



