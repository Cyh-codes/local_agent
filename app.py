"""
app.py - LocalDesk Agent 现代化交互面板
运行方式: streamlit run app.py
左侧常驻工作区与一键 Undo 回滚，右侧流式呈现 Agent 思考与执行轨迹
"""

import streamlit as st
from model_client import LocalModel
from environment import LocalDeskEnvironment
from undo_manager import UndoManager
from agent import LocalDeskAgent

st.set_page_config(page_title="LocalDesk Agent", page_icon="🖥️", layout="wide")

# 初始化环境与单例
if "env" not in st.session_state:
    st.session_state.env = LocalDeskEnvironment()
if "model" not in st.session_state:
    st.session_state.model = LocalModel()
if "undo_mgr" not in st.session_state:
    st.session_state.undo_mgr = UndoManager()

# --- 1. 左侧常驻帮助与控制侧边栏 ---
with st.sidebar:
    st.title("🖥️ LocalDesk 控制台")
    st.markdown("---")
    st.info(f"📁 **当前工作区**: `{st.session_state.env.root_dir.name}`")

    with st.expander("🛠️ 可用工具与功能说明", expanded=True):
        st.markdown("""
        - **`scan_directory`**：检索目录文件元数据
        - **`read_file`**：按行切片安全读文件
        - **`batch_rename`**：批量重命名 (受 Undo 保护)
        - **`finish`**：提交最终答复
        """)

    st.markdown("---")
    st.subheader("🛡️ 事务回滚区")
    if st.button("↩️ 一键撤销上步操作 (Undo)", use_container_width=True):
        success, msg = st.session_state.undo_mgr.undo_last_batch()
        if success:
            st.success(msg)
        else:
            st.warning(msg)

# --- 2. 右侧主工作区：对话与执行流 ---
st.title("🤖 LocalDesk 端侧自动化工作台")
st.caption("基于 RTX 4060 端侧 7B 模型 + Python 确定性执行沙箱")

if "chat_history" not in st.session_state:
    st.session_state.chat_history = []

for role, text in st.session_state.chat_history:
    with st.chat_message(role):
        st.markdown(text)

user_input = st.chat_input("输入你的自动化任务，例如：帮我把当前目录下的所有 .md 文件重命名加上 backup_ 前缀...")

if user_input:
    st.session_state.chat_history.append(("user", user_input))
    with st.chat_message("user"):
        st.markdown(user_input)

    with st.chat_message("assistant"):
        with st.status("🧠 Agent 正在思考与执行...", expanded=True) as status:
            agent = LocalDeskAgent(model=st.session_state.model, env=st.session_state.env)
            result = agent.run(user_input)
            status.update(label="✅ 任务执行完毕！", state="complete", expanded=False)

        st.markdown(result)
        st.session_state.chat_history.append(("assistant", result))

