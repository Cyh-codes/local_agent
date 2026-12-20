# LocalDesk Agent —— 端侧 7B 个人电脑自动化助手

> 面向本地隐私场景的轻量级端侧自动化 Agent，拒绝重型黑盒框架，使用原生 Python + 本地 7B 模型构建**可审计、可原子回滚、有物理沙箱与状态机外骨骼防护**的个人电脑管理中枢。

![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![Model](https://img.shields.io/badge/Local%20LLM-Qwen2.5--Coder--7B-green)
![Tests](https://img.shields.io/badge/pytest-18%2F18%20PASS-brightgreen)
![MCP](https://img.shields.io/badge/Protocol-MCP%202024--11--05-purple)
![Branch](https://img.shields.io/badge/Branch-refactor%2Findustrial--upgrade-blueviolet)
![CI](https://github.com/Cyh-codes/local_agent/actions/workflows/ci.yml/badge.svg?branch=refactor%2Findustrial-upgrade)
![License](https://img.shields.io/badge/License-MIT-black)

---

## 一、设计理念：为什么不用 LangChain？

日常桌面文件整理、长日志排查、Git 开发日报复盘等场景涉及大量私有代码与笔记，不适合直接上传公有云 API。`LocalDesk Agent` 坚持 **「确定性算法负责事实，端侧 7B 负责意图推演，Python 外骨骼负责安全兜底」**：
- **零重型框架依赖**：不引入 LangChain / LlamaIndex，直接用原生 Python + OpenAI 兼容 `/v1/chat/completions` 通信，异常链路、Token 截断与状态跃迁 100% 透明可控。
- **确定性优先**：8KB 流式 SHA-256 查重、路径囚禁沙箱、2PC 批量预检、Saga 补偿事务栈、Git `--numstat` 证据抽取全部由确定性代码完成。
- **纵深安全防御**：Function Calling 契约校验 + 物理沙箱路径囚禁 + 状态机外骨骼防环/反谎报 + `batch_id` 批次原子回滚。

---

## 二、两分支演进差异（`main` vs `refactor/industrial-upgrade`）

| 演进维度 | `main`（稳定基线 · 28/28 压测通过） | `refactor/industrial-upgrade`（当前分支 · 工业级闭环） |
| :--- | :--- | :--- |
| **架构组织** | `agent_loop.py` 单文件集中式 ReAct 循环 + `if/elif` 工具分发 | 参考 `mini-swe-agent` 三层解耦：`agent.py`（调度）+ `model_client.py`（模型适配）+ `environment.py`（`TOOL_REGISTRY` 注册表动态分发） |
| **工具协议** | 单文本巨型 JSON Prompt + Pydantic `ToolCallDecision` | 原生 OpenAI 兼容 **Function Calling**（11 个独立 Tool Schema 参数隔离）+ `FormatError` Few-shot 自动纠偏 |
| **安全沙箱与外骨骼** | `sandbox.py` + `harness.py` 接入 `agent_loop.py` | **全量接线闭环**：所有 11 个工具在 `environment.py` 内强制过 `sandbox.py` / `obsidian_tools.py`；`ActionLoopGuard`（支持翻页不误杀）+ `ExecutionContext` + `VerificationGate` 完整接入 `agent.py` |
| **大输出上下文保护** | 固定 1500 字符首页切片（易丢失日志尾部） | **Head-Tail 6000 字符硬截断守卫**，同时保留首尾关键信息并注入 `<warning>` 引导精准翻页/检索 |
| **事务回滚与跨盘兼容** | 单条事务撤销（`undo_last_operation`），底层使用 `Path.rename` | **`batch_id` 批次原子回滚**（支持 `rename`/`move`/`create_file`/`write_overwrite` 快照还原 + 三道安检），底层全量切换 **`shutil.move`** 兼容 Windows 跨盘符移动 |
| **交互、协议与可观测性** | 仅 CLI，查重清理内嵌阻塞式 `input()`，无运行轨迹落盘 | CLI + **Streamlit 双栏工作台 (`app.py`)** 共享 `UndoManager`；新增 **标准 MCP Server (`mcp_server.py`)**（JSON-RPC 2.0 over stdio，支持 Claude Desktop/Cursor 直接挂载沙箱工具）；查重经 `dry_run` + `confirm_callback` 解耦 `input()`；每步落盘 **`.traj.json`**（含 **Token 用量与首字延迟 TTFT** 埋点）+ GitHub Actions CI |

---

## 三、最新验证与 A/B 评测摘要

完整测试与对照详情见：
- [`AB_EVAL_REPORT.md`](./AB_EVAL_REPORT.md) —— `refactor/industrial-upgrade` 最新 15 项 `pytest` 与 `main` vs `refactor` A/B 对照报告
- [`BENCHMARK_REPORT.md`](./BENCHMARK_REPORT.md) —— `main` 分支 28/28 RTX 4060 实弹压测基线报告
- [`MODEL_EVALUATION_REPORT.md`](./MODEL_EVALUATION_REPORT.md) —— RTX 4060 端侧多模型（3B / 7B / 14B / R1）实测选型指南

| 验证套件 | 结果 | 关键实测结论 |
| :--- | :---: | :--- |
| **`pytest` 自动化回归** (`tests/test_industrial_upgrade.py`) | **18 / 18 PASS** | 契约拦截、全工具沙箱、Vault 挂载、流式 SHA-256、解耦 `input()`、跨盘符 `shutil.move`、2PC + 批次 Undo 三道安检、`ActionLoopGuard`、`VerificationGate`、Head-Tail 截断、重试/流式、Streamlit `AppTest`、**标准 MCP Server 握手与沙箱拦截**、**Token/TTFT 轨迹埋点**全绿 |
| **离线基准回归** (`benchmark.py --mock`) | **5 / 5 PASS** | 100% 完成率，平均 2.2 轮 |
| **确定性 A/B 对照** (`ab_eval.py --mode deterministic`) | **`main` 4/6 (66.7%) → `refactor` 6/6 (100.0%)** | `refactor` 彻底解决大日志丢尾（Head-Tail 6000）、批量改名单次原子撤销（`batch_id`）及 `.traj.json` 轨迹覆盖率 `0% -> 100%` |
| **RTX 4060 Ollama 真机 A/B** (`ab_eval.py --mode ollama`) | **待本地 RTX 4060 运行回填** | 当前云端 ARM64 无本地 GPU，严格标“未测”，拉取分支后执行一行命令即可实跑 |

---

## 四、项目结构（`refactor/industrial-upgrade` 分支）

```text
local_agent/
├── agent.py                  # 认知调度中枢：外骨骼接线、FormatError 自愈、.traj.json 落盘与 CLI 入口
├── model_client.py           # 原生 Function Calling 适配层（11 工具 Schema、超时退避重试、SSE 流式重组）
├── environment.py            # 可信执行环境（TOOL_REGISTRY、全量沙箱校验、Head-Tail 6000 截断、批次 Undo）
├── exceptions.py             # 控制流中断异常体系（Submitted / LimitsExceeded / FormatError）
├── sandbox.py                # 纵深物理沙箱：Path.resolve() 囚禁 + 敏感目录/核心文件/高危后缀黑名单
├── harness.py                # 状态机外骨骼：ActionLoopGuard / ExecutionContext / VerificationGate
├── undo_manager.py           # Saga 事务账本：batch_id 批次原子回滚 + 三道安检 + 覆盖快照还原
├── file_tools.py             # 8KB 流式 SHA-256 查重、解耦 input() 清理、shutil.move 跨盘符移动、2PC 预检
├── obsidian_tools.py         # Obsidian Vault 挂载沙箱（动态读 OBSIDIAN_VAULT_ROOT）、Frontmatter 与无损追加
├── git_tools.py              # git log --numstat 真实提交证据链抽取与聚合
├── app.py                    # Streamlit 双栏交互工作台（共享 UndoManager + 清理开关 + 指标面板）
├── mcp_server.py             # 标准 MCP (Model Context Protocol) JSON-RPC 2.0 stdio 服务端
├── benchmark.py              # 自动化端到端基准（支持 --mock 离线回归与本地 Ollama 实弹）
├── ab_eval.py                # main vs refactor/industrial-upgrade 一键 A/B 对照评测器
├── .github/workflows/ci.yml  # GitHub Actions CI（pytest + benchmark + 确定性 A/B 回归）
├── tests/
│   └── test_industrial_upgrade.py  # 18 项全量回归测试套件
├── agent_loop.py / schema.py / test_llm.py / report_generator.py  # main 基线兼容模块（供 A/B 对照）
├── AB_EVAL_REPORT.md         # A/B 对照实测报告
├── BENCHMARK_REPORT.md       # main 分支 28 项实弹压测报告
└── MODEL_EVALUATION_REPORT.md # 端侧多模型实测选型指南
```

---

## 五、快速开始

### 1. 环境与依赖

```bash
python -m venv .venv
# Linux / macOS
source .venv/bin/activate
# Windows PowerShell
# .\.venv\Scripts\Activate.ps1

pip install -r requirements.txt
ollama pull qwen2.5-coder:7b
```

可选配置 Obsidian 同步目录（绝不硬编码本机路径）：
```bash
export OBSIDIAN_VAULT_ROOT="$HOME/Documents/Obsidian_Vault"
# Windows PowerShell: $env:OBSIDIAN_VAULT_ROOT="D:\Path\To\Your\Obsidian_Vault"
```

### 2. 启动方式

```bash
# 方式 A：Streamlit 双栏可视化工作台（推荐）
streamlit run app.py

# 方式 B：交互式 CLI（支持任务执行与 /undo 一键批次撤销）
python agent.py

# 方式 C：以标准 MCP Server (stdio) 暴露给 Claude Desktop / Cursor / 任意 MCP 客户端
python mcp_server.py --root .
```

### 3. 运行自动化测试与 A/B 评测

```bash
# 全量回归测试（18 项用例，无需 GPU）
pytest -v

# 离线确定性 A/B 对照
python ab_eval.py --mode deterministic

# 本地 RTX 4060 + Ollama 真机实弹 A/B 对照
python ab_eval.py --mode ollama --model qwen2.5-coder:7b
```

---

## License

MIT
