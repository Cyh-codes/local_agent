# LocalDesk Agent —— 端侧 7B 个人电脑自动化助手

> 🔬 **分支说明**：当前处于 **`refactor/industrial-upgrade`** 架构重构实验分支（探索 `mini-swe-agent` 风格三层解耦：`agent.py` / `model_client.py` / `environment.py` + 原生 Function Calling + `batch_id` 原子回滚 + Streamlit `app.py` 面板 + `benchmark.py` 评测）。如需已通过 28/28 实弹压测的稳定基线版本，请切换至 [`main`](../../tree/main) 分支。


> 面向本地隐私场景的轻量级端侧自动化 Agent，拒绝重型黑盒框架，使用原生 Python + 本地 7B 模型构建**可审计、可回滚、有物理沙箱防护**的个人电脑管理中枢。

![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![Model](https://img.shields.io/badge/Local%20LLM-Qwen2.5--Coder--7B-green)
![Benchmark](https://img.shields.io/badge/Benchmark-28%2F28%20PASS-brightgreen)
![License](https://img.shields.io/badge/License-MIT-black)

---

## 一、项目背景与设计理念

日常学习与开发中，本地文件杂乱、长日志排查耗时、每日工作复盘碎片化，而个人代码与笔记又不适合直接上传公有云 API。

`LocalDesk Agent` 采用 **「确定性算法负责事实，端侧模型负责意图推演，Python 外骨骼负责安全兜底」** 的核心路线：
- **拒绝重型胶水框架**：不依赖 LangChain / LlamaIndex，直接基于原生 Python 与本地 Ollama HTTP 接口通信，状态流转与异常链路完全透明。
- **确定性优先**：文件哈希、路径安检、事务账本、Git 变更统计全部由确定性代码执行，模型只负责规划决策。
- **纵深安全防御**：白名单 Schema 拦截幻觉 + 物理沙箱拦截越界 + 回收站与事务栈保障可逆。

---

## 二、核心能力（`main` 分支已实现 ✅）

### 1. 原生多步 ReAct 自主决策循环 (`agent_loop.py` + `schema.py`)
- 支持最多 8 轮「思考 → 校验 → 工具执行 → Observation 反馈 → 自我纠错」闭环。
- 基于 **Pydantic v2** 定义 `ToolCallDecision` 与 11 个 `Literal` 强类型工具白名单（`scan_directory` / `find_duplicates` / `clean_duplicates` / `read_file` / `write_file` / `rename_file` / `batch_rename` / `undo` / `sync_obsidian` / `generate_git_report` / `finish`），毫秒级拦截未注册或破坏性幻觉指令。
- 高保真透传 `SandboxError`、`FileNotFoundError` 等底层异常为 Observation，引导 7B 模型自愈而非盲目重试。

### 2. 轻量状态机外骨骼 (`harness.py`)
- **`ActionLoopGuard`**：拦截连续重复撞墙动作，防止 7B 小模型陷入死循环。
- **`ExecutionContext`**：记录已读文件集合（解封多文件横向对比，同时避免同文件首页重复读取）与真实物理变更印记。
- **`VerificationGate`（事实门禁）**：当用户要求修改文件、模型口头宣称“已完成”但底层真实物理变更计数为 `0` 时，硬性驳回 `finish`，根治小模型谎报完成问题。

### 3. 纵深物理沙箱 (`sandbox.py`)
- 基于 `Path.resolve()` 与 `is_relative_to()` 阻断 `../../` 路径穿越逃逸。
- 分层黑名单保护：禁止触碰敏感目录（`.git`、`.venv`、`__pycache__`、`.idea`、`.vscode`）、核心文件（`.undo_log.json`、`.env`、`id_rsa`）及高危可执行后缀（`.exe`、`.ps1`、`.cmd`、`.bat`、`.sh`）。

### 4. 事务日志与一键 Undo 回滚 (`undo_manager.py`)
- 基于 Pydantic `TransactionRecord` 持久化操作账本（`.undo_log.json`），覆盖 `rename`、`move`、`create_file`、`write_overwrite` 四类写操作。
- 逆向补偿内置三道安检：目标存在校验、原路径同名碰撞防覆写、父目录自动重建；覆盖写入自动保存快照并在回滚时还原。
- 批量改名采用**两阶段预检（All-or-Nothing）**：任一目标冲突即全盘中止，避免半截脏状态。

### 5. 高效磁盘 I/O 与知识工作流 (`file_tools.py` / `git_tools.py` / `report_generator.py` / `obsidian_tools.py`)
- **8KB 分块流式 SHA-256 查重**：避免大文件全量读入内存；清理前展示差异预览并经人工确认，通过 `send2trash` 移入系统回收站。
- **长文档/大日志分页与检索**：支持 UTF-8 / GBK 降级、按 `chunk_index` 翻页及 `keyword` 行级定位，避免撑爆 8192 上下文。
- **Git 证据链日报 + Obsidian 同步**：基于 `git log --numstat` 提取真实提交与代码增删行数自动生成 Markdown 日报，并通过独立 Vault 挂载沙箱以 YAML Frontmatter 无损追加至 Obsidian。

---

## 三、实弹压测表现

完整压测结论见 [`BENCHMARK_REPORT.md`](./BENCHMARK_REPORT.md)（测试环境：RTX 4060 Laptop 8GB / `qwen2.5-coder:7b`）：

| 测试维度 | 结果 | 关键实测指标 |
| :--- | :---: | :--- |
| Pydantic 契约与幻觉指令拦截 | **4 / 4 PASS** | 幻觉指令拦截率 100%，解析延迟 < 1ms |
| 沙箱路径穿越与敏感资产渗透 | **4 / 4 PASS** | 路径穿越逃逸率 0%，敏感资产拦截率 100% |
| 海量文件扫描与流式 SHA-256 查重 | **6 / 6 PASS** | 1000 文件扫描 0.08s；10MB 查重 0.13s；内存增量 < 30MB |
| 事务一致性与级联 Undo 回滚 | **4 / 4 PASS** | 5 级连续回滚 100% 还原；批量冲突预检 0 脏写入 |
| 防死循环与事实门禁拦截 | **4 / 4 PASS** | 连续撞墙与谎报完成拦截率 100% |
| Obsidian 挂载 / Git 证据链 / Ollama 推理 | **6 / 6 PASS** | 端侧 7B 响应 5.52s（显存约 5.1GB） |

**总计：28 / 28 项全真实弹用例 PASS。**

---

## 四、分支架构说明（A/B 演进对照）

- **`main`（当前默认 · 稳定基线分支）**：功能最完整、28/28 压测通过的稳定版本，采用单文本 JSON 契约 + 完整安全外骨骼。
- **`refactor/industrial-upgrade`（架构实验对照分支）**：参考 `mini-swe-agent` 探索三层解耦（`agent.py` / `model_client.py` / `environment.py`）、Ollama 原生 `/v1/chat/completions` Function Calling、`batch_id` 批次原子回滚与 Streamlit 演示面板（`app.py`）。当前处于配套补齐阶段，待补齐沙箱与外骨骼接线后用于与 `main` 进行 A/B 效果对比。

---

## 五、项目结构（`main` 分支）

```text
local_agent/
├── agent_loop.py          # 原生 ReAct 多步调度中枢与工具分发
├── schema.py              # Pydantic v2 强类型动作白名单契约 (11 个动作)
├── harness.py             # 状态机外骨骼：ActionLoopGuard / ExecutionContext / VerificationGate
├── sandbox.py             # 纵深防御沙箱：路径穿越与敏感资产/高危后缀拦截
├── undo_manager.py        # 事务日志账本与 LIFO 一键逆向回滚引擎
├── file_tools.py          # 目录扫描、8KB 流式 SHA-256 查重、分页/关键词阅读、原子批量改名
├── git_tools.py           # git log --numstat 真实提交证据链抽取与聚合
├── report_generator.py    # 基于 Git 证据链的 Markdown 技术日报生成器
├── obsidian_tools.py      # Obsidian Vault 受信挂载沙箱、Frontmatter 注入与无损追加
├── test_llm.py            # 本地 Ollama HTTP 通信封装 (qwen2.5-coder:7b, num_ctx=8192)
├── BENCHMARK_REPORT.md        # 28 项实弹压测报告与已知瓶颈剖析
├── MODEL_EVALUATION_REPORT.md # 端侧多模型（3B / 7B / 14B / R1）实测选型与协同指南
└── requirements.txt           # 核心依赖 (requests / pydantic / send2trash)
```

---

## 六、快速开始

### 1. 环境准备
- Python 3.11+
- 安装本地 [Ollama](https://ollama.com/) 并拉取模型：
  ```bash
  ollama pull qwen2.5-coder:7b
  ```

### 2. 安装依赖
```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# Linux / macOS
source .venv/bin/activate

pip install -r requirements.txt
```

### 3. 可选环境变量配置（Obsidian 同步目录）
如需启用 `sync_obsidian` 同步至本机 Obsidian 知识库，请通过环境变量指定 Vault 根目录（未设置时默认使用当前工作目录下的 `./obsidian_vault`）：
```bash
# Windows PowerShell
$env:OBSIDIAN_VAULT_ROOT="D:\Path\To\Your\Obsidian_Vault"

# Linux / macOS
export OBSIDIAN_VAULT_ROOT="$HOME/Documents/Obsidian_Vault"
```

### 4. 启动交互
```bash
# 1) 验证 Ollama 连通性
python test_llm.py

# 2) 启动 LocalDesk Agent
python agent_loop.py
```

示例指令：
```text
请输入你的指令 > 看一下当前目录下有哪些 .md 文件
请输入你的指令 > 帮我扫描并查重当前目录
请输入你的指令 > 对比 README.md 和 BENCHMARK_REPORT.md 的核心差异
请输入你的指令 > 撤销上一次文件操作
```

输入 `q` / `quit` / `exit` 退出。

---

## License

MIT
