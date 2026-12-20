"""
app.py - LocalDesk Agent 双栏工作台（Streamlit）
运行方式: streamlit run app.py

特点：
1. 与 LocalDeskEnvironment 共享同一 UndoManager 实例，左侧常驻待回滚批次计数与一键原子 Undo 按钮（含三道安检反馈）。
2. 通过 confirm_callback 与 dry_run 解耦重复文件清理，彻底消除阻塞式 input()。
3. 右侧实时展示对话流、外骨骼拦截指标与每步工具调用轨迹。
"""

import streamlit as st

from agent import LocalDeskAgent
from environment import LocalDeskEnvironment
from model_client import LocalModel

st.set_page_config(page_title="LocalDesk Agent", page_icon="🖥️", layout="wide")


def _init_session_state() -> None:
    if "allow_cleanup" not in st.session_state:
        st.session_state.allow_cleanup = False
    if "env" not in st.session_state:
        st.session_state.env = LocalDeskEnvironment(
            confirm_callback=lambda _keep, _del: bool(st.session_state.get("allow_cleanup", False))
        )
    if "model" not in st.session_state:
        st.session_state.model = LocalModel()
    if "chat_history" not in st.session_state:
        st.session_state.chat_history = []
    if "last_metrics" not in st.session_state:
        st.session_state.last_metrics = None


_init_session_state()
env: LocalDeskEnvironment = st.session_state.env
undo_mgr = env.undo_mgr

# --- 1. 左侧常驻控制台：工作区、安全开关、一键批次 Undo 回滚 ---
with st.sidebar:
    st.title("🖥️ LocalDesk 控制台")
    st.markdown("---")
    st.info(f"📁 **沙箱工作区**: `{env.root_dir.name}`")

    st.session_state.allow_cleanup = st.toggle(
        "允许移入回收站（关闭时查重仅 Dry-Run 预览）",
        value=st.session_state.allow_cleanup,
    )

    with st.expander("🛠️ 受沙箱保护的工具集", expanded=False):
        st.markdown(
            """
            - `scan_directory`：目录元数据扫描
            - `read_file`：按行切片 / 关键词检索
            - `write_file`：快照保护写入
            - `rename_file` / `batch_rename`：2PC 预检 + 跨盘符移动
            - `find_duplicates` / `clean_duplicates`：8KB 流式 SHA-256 查重与解耦清理
            - `undo`：batch_id 批次原子回滚
            - `sync_obsidian` / `generate_git_report`：知识库与 Git 日报
            """
        )

    st.markdown("---")
    st.subheader("🛡️ 事务回滚区（三道安检）")
    pending_batches = undo_mgr.list_committed_batches()
    st.caption(f"当前可回滚批次：**{len(pending_batches)}** 个")
    if st.button("↩️ 一键原子撤销最近批次 (Undo)", use_container_width=True):
        success, msg = undo_mgr.undo_last_batch()
        if success:
            st.success(msg)
        else:
            st.warning(msg)

    if st.session_state.last_metrics:
        st.markdown("---")
        st.subheader("📊 最近一次执行指标")
        st.json(st.session_state.last_metrics)

# --- 2. 右侧主工作区：对话与轨迹展示 ---
st.title("🤖 LocalDesk 端侧自动化工作台")
st.caption("原生 Function Calling + 物理沙箱 + 状态机外骨骼（ActionLoopGuard / VerificationGate）+ 批次 Undo")

for role, text in st.session_state.chat_history:
    with st.chat_message(role):
        st.markdown(text)

user_input = st.chat_input("输入自动化任务，例如：扫描当前目录并总结 README.md 前 20 行...")

if user_input:
    st.session_state.chat_history.append(("user", user_input))
    with st.chat_message("user"):
        st.markdown(user_input)

    with st.chat_message("assistant"):
        with st.status("🧠 Agent 正在推理与安全执行...", expanded=True) as status:
            agent = LocalDeskAgent(model=st.session_state.model, env=env, verbose=False)
            result = agent.run(user_input)
            st.session_state.last_metrics = agent.last_metrics
            status.update(label="✅ 执行完毕", state="complete", expanded=False)

        st.markdown(result)
        st.session_state.chat_history.append(("assistant", result))
