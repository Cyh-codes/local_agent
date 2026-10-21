# LocalDesk Agent —— 端侧 7B 个人电脑自动化助手

> 面向本地隐私场景的轻量级端侧自动化 Agent，解决日常文件混乱、工作复盘耗时与信息碎片化问题。
> **核心特色**：纯离线运行、确定性算法防幻觉、具备「差异预览 + 人工确认」安全机制。

![Python](https://img.shields.io/badge/Python-3.11%2B-blue)
![Model](https://img.shields.io/badge/Local%20LLM-Qwen2.5--7B--Instruct-green)
![License](https://img.shields.io/badge/License-MIT-black)

> ⚠️ **状态声明（2026-10-08 校准）**：本 README 此前把 Undo 回滚与 Playwright 采集写成了"已完成功能"，
> 实际代码中**并不存在**。现已按真实进度修正：**已实现**的功能见下方"核心功能（已实现）"，
> **未实现**的全部移入 [`TODO.md`](./TODO.md)。进度以 TODO 为唯一真相源。

---

### 项目背景与解决的痛点

在日常学习与开发中，电脑常面临以下痛点：

* **下载目录混乱堆积**：命名随意、存在大量副本与同名文件，人工手动整理耗时且枯燥。
* **工作复盘碎片化**：每天写了哪些代码、改了哪些文件散落在各个仓库中，整理日报繁琐。
* **隐私顾虑**：个人笔记、本地代码和求职简历等敏感数据，不便直接上传给公有云商用 API。

LocalDesk Agent 基于端侧 7B 小模型结合 Python 确定性工具链，目标是实现一个离线可用、操作可逆、结果可溯源的桌面管理中枢。

---

### 核心功能（已实现 ✅）

* **智能文件管家**：递归扫描指定目录，提取文件名、体积、后缀等元数据；支持按后缀过滤（`.md` / `.py` 等）。
* **SHA-256 分块查重**：8KB 分块流式计算文件指纹，字典分组找出完全重复的文件，**不需要把整个文件读进内存**。
* **安全清理（HITL 人工确认）**：清理前在终端打印「保留 / 待清理」差异清单，必须人工输入 `y` 才执行；删除走 `send2trash` 移入系统回收站，**不是物理粉碎，随时可在回收站还原**。
* **结构化决策安检**：模型输出的动作必须通过 Pydantic v2 `Literal` 白名单校验，幻觉指令（如 `destroy_computer`）会被直接拦截。
* **文档安全读取 + 两阶段总结**：读取文本文件（UTF-8 / GBK 降级兼容 + 长度截断防上下文爆炸），再喂回模型生成条理化的中文总结。支持注入当前系统时间做时间感知判断。
* **Git 证据链统计**：通过 `git log --numstat` 抽取真实提交记录与代码变更行数，产出 `git_daily_evidence.json`，供生成带真实 commit hash 的日报使用。

## 规划中 / 未实现（⏳ 见 TODO）

* **操作事务日志 + 一键 Undo 回滚** —— ⏳ 未实现（`TODO.md` D13，当前最高优先）
* **沙箱目录限制**（越界写直接拒绝）—— ⏳ 未实现（D12）
* **原生 Tool Calling 多步 ReAct 循环** —— ⏳ 未实现，当前 `agent_loop.py` 是**单步路由**（一次决策 → 一次工具 → 返回），尚未具备多步自主拆解能力
* **错误自愈 / 上下文压缩 / 重复调用熔断** —— ⏳ 未实现
* **`rich` 彩色流式 CLI** —— ⏳ 未实现
* **Playwright 定点网页资讯采集** —— ⏳ 未实现，已降级为 v1.x 可选项
* **Obsidian Vault 自动写入** —— ⏳ 未实现

---

### 快速开始

### 1. 环境要求

* Python 3.11+
* 本地 [Ollama](https://ollama.com/)，并已拉取模型：

```bash
ollama pull qwen2.5:7b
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

### 3. 确认本地模型连通

```bash
python test_llm.py
```

能打印出模型返回的 JSON 即表示 Ollama 通信正常（默认地址 `http://localhost:11434`）。

### 4. 启动 Agent

```bash
python agent_loop.py
```

进入交互循环后直接输入中文指令，例如：

```text
请输入你的指令 > 看一下当前目录下有哪些 .md 文件
请输入你的指令 > 帮我清理重复文件
请输入你的指令 > 读一读 plan.md，给我总结
```

输入 `q` / `quit` / `exit` 退出。

---

## 项目结构

```text
local_agent/
├── agent_loop.py       # Agent 决策与执行中枢（当前为单步路由，待升级为 ReAct 循环）
├── schema.py           # Pydantic 动作白名单与结构化安检契约
├── file_tools.py       # 文件扫描、SHA-256 分块查重、安全回收站、差异预览与 HITL 确认
├── git_tools.py        # git log --numstat 证据链抽取与统计
├── test_llm.py         # 本地 Ollama 通信函数（ask_local_llm）与连通性自测
├── TODO.md             # ⭐ 进度唯一真相源（含断档记录与防断档机制）
├── plan.md             # 历史计划存档（2026-09-20，任务已全部完成）
├── study.md            # 学习笔记
├── LocalDesk_Agent.md  # 项目总体设计文档
└── requirements.txt
```

---

## 技术路线

1. **拒绝重型框架**：不引入 LangChain / LlamaIndex 等胶水层，直接用原生 Python + HTTP 协议与本地模型交互，保证每一行代码的因果关系都可见、可讲。
2. **确定性优先**：把"需要判断的"交给模型，"需要准确的"交给 Python 标准库（哈希、路径、Git 命令）。模型只负责决策，不负责事实。
3. **安全默认**：一切破坏性操作都必须先预览、再人工确认、最后走回收站，且（规划中）可一键回滚。

---

## License

MIT
