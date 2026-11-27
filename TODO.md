# LocalDesk Agent - 学习与开发 TODO

## 📅 每日打卡

| 日期 | 核心任务 | 代码 / 产物 | 状态 |
| :---: | :--- | :--- | :--- |
| **09/16** | 虚拟环境配置 + 本地 Ollama 通信打通 + 结构化 JSON 提示初体验 | `test_llm.py` | ✅ 已完成 |
| **09/17** | `pathlib` 目录递归扫描 + 8KB分块 SHA-256 哈希计算 + 字典分组查重算法 | `file_tools.py` | ✅ 已完成 |
| **09/18** | Pydantic v2 强类型约束 + 打造首版 Agent 动作决策与执行中枢 | `schema.py`, `agent_loop.py` | ✅ 已完成 |
| **09/20** | 集成 `send2trash` 安全回收站 + 差异预览 + HITL 人工确认刹车系统 | `file_tools.py`, `plan.md` | ✅ 已完成 |
| **09/29** | 安全文档读取器 + 时间感知注入 + 后缀过滤 + Git证据链统计 (D6-D8) | `agent_loop.py`, `git_tools.py` | ✅ 已完成 |
| **10/09** | 项目时间线重对齐 + 启动原生 ReAct 多步自主思考循环战役 | `plan.md`, `TODO.md` | ✅ 已完成 |
| **10/12** | **手敲攻克 D9：原生 ReAct 状态循环 + 防爆截断 + 换装 qwen2.5-coder:7b** | `schema.py`, `agent_loop.py`, `test_llm.py` | ✅ 已完成 |
| **10/13** | **攻坚 D10：基于真实 Git 证据链自动生成 Markdown 技术开发日报** | `report_generator.py`, `git_tools.py`, `reports/` | ✅ 已完成 |
| **10/14** | **攻克 D11：操作日志记录与一键撤销回滚机制 (Undo - 事务安全核心杀手锏)** | `undo_manager.py`, `file_tools.py`, `schema.py`, `agent_loop.py` | ✅ 已完成 |
| **10/16** | **手敲攻克 D12：沙箱目录限制 + 危险指令拦截加固 (安全红线 · 防越界与敏感保护)** | `sandbox.py`, `file_tools.py`, `agent_loop.py` | ✅ 已完成 |
| **10/18** | **手敲攻克 D13：Obsidian 本地笔记 Vault 自动写入与关联 (受信沙箱 + 智能追加)** | `obsidian_tools.py`, `schema.py`, `agent_loop.py` | ✅ 已完成 |
| **10/20** | **攻坚 D14：GA+PI 混合外骨骼剪裁重构 + 第二阶段端到端状态机全量验收封板** | `harness.py`, `agent_loop.py`, `schema.py` | ✅ 已完成 |

---

## 📋 任务清单（全新动态实战排期 · 对齐 D:/dev/计划 总指挥部）

### 第一阶段：底层基座与模型执行闭环 (09/11 ～ 09/29 已全量收官 ✅)
- [x] **D1**：安装配置 Ollama，拉取 `qwen2.5:7b` 本地模型
- [x] **D2**：搭建 `.venv` 虚拟环境，跑通 `test_llm.py` 本地通信
- [x] **D4 (提前完成)**：使用 `pathlib` 递归扫描文件、提取元数据（体积/后缀/绝对路径）
- [x] **D5 (核心完成)**：分块流式 SHA-256 文件哈希提取 + 字典映射查重算法
- [x] **D3**：提示词约束输出 JSON + 引入 Pydantic v2 强类型校验与容错修复
- [x] **D5 (扩展)**：集成 `send2trash` 实现安全移入回收站机制（防止物理误删）
- [x] **D6**：多格式文档读取 + 两阶段工具增强总结循环 (`read_file_content`)
- [x] **D7**：第一阶段收官：跑通端到端文件分类与安全查重清理闭环

### 第二阶段：核心 ReAct 状态循环与安全执行引擎 (10/09 ～ 10/22 攻坚进行中 🎯)
- [x] **D8**：Git 提交记录与代码变更统计 (`git log --numstat`，生成 `git_daily_evidence.json`)
- [x] **D9**：**原生多步 ReAct 自主状态循环**（`for step in range(1, max_steps + 1)`，工具观察 Observation 喂回记忆，防爆截断，换装 `qwen2.5-coder:7b`）✅
  - [x] **D9.1【小模型护栏补丁 · 破除死循环】**：
    - [x] `test_llm.py`：注入 Ollama `options`（`num_ctx: 8192` 扩容防截断，`temperature: 0.1` 抑制幻觉）
    - [x] `agent_loop.py`：优化长文本截断策略（首尾切片 300+300 字，防止长文档挤爆 7B 注意力）
    - [x] `agent_loop.py`：增加 Runtime 状态机去重拦截（连续重复读取同文件时硬拦截，强行唤醒 `finish` 总结）
- [x] **D10**：**基于真实数据（Git + 本地活动）自动生成 Markdown 技术开发日报**（证据提取 ➔ 深度总结 ➔ 自动持久化落盘）✅
- [x] **D11【核心突破】**：**操作日志记录与一键撤销回滚机制 (Undo - 事务安全核心杀手锏)** ✅
  - [x] **D11.1【原子事务模型】**：设计 `TransactionRecord` 契约与 `.undo_log.json` 栈存储（由用户独立手敲）
  - [x] **D11.2【Undo 核心引擎】**：编写 `undo_manager.py`，实现单步撤销 `undo_last()` 与逆向恢复算法
  - [x] **D11.3【工具集成与安检】**：在 `file_tools.py` 写操作中注入事务记录，并在 `schema.py` / `agent_loop.py` 挂载 `undo` 动作
  - [x] **D11.4【端到端实操验收】**：模拟文件重命名/归档后，通过 Agent 自然语言一键无损撤销还原
- [x] **D12【安全红线】**：**沙箱目录限制 + 危险指令拦截加固 (安全红线与路径越界防护)** ✅
  - [x] **D12.1【沙箱核心引擎】**：编写 `sandbox.py`，实现 `Path.resolve()` 与 `is_relative_to()` 路径穿越硬拦截
  - [x] **D12.2【敏感黑名单拦截】**：封锁 `.git`、`.venv`、`.undo_log.json` 及高危可执行后缀 (`.exe`, `.bat` 等)
  - [x] **D12.3【工具层安检贯通】**：在 `file_tools.py` 扫描、读取、重命名全部注入沙箱校验
  - [x] **D12.4【ReAct 观察自愈闭环】**：在 `agent_loop.py` 注入沙箱红线守则并捕获 `SandboxError` 转化为 Observation 自愈
- [x] **D13【生态闭环】**：**Obsidian 本地笔记 Vault 自动写入与关联 (受信沙箱 + 智能追加)** ✅
  - [x] **D13.1【受信挂载沙箱】**：编写 `obsidian_tools.py`，实现 `validate_vault_path()` 针对外部 Vault 的严格边界安检与 `.obsidian` 配置隔离
  - [x] **D13.2【元数据与无损追加】**：实现 `build_frontmatter()` 与 `sync_daily_til_to_vault()`，当天笔记已存在时智能无损追加，保护用户原有笔记资产
  - [x] **D13.3【Pydantic 与 ReAct 接线】**：在 `schema.py` 注册 `sync_obsidian` 动作与 `note_content` 字段，并在 `agent_loop.py` 调度执行
- [x] **D14【第二阶段收官封板】**：**GA + PI 混合外骨骼剪裁重构与端到端全量状态机验收** ✅
  - [x] **D14.1【轻量外骨骼引擎】**：编写 `harness.py`（动作防环器 `ActionLoopGuard` + 已读集合追踪 `ExecutionContext`）✅
  - [x] **D14.2【解封多文件与总线打通】**：✅
    - [x] 废除 `agent_loop.py` 粗暴子串判断，换用 `ctx.is_already_read()`，解封多文件横向比对 ✅
    - [x] 挂载 `ActionLoopGuard` 掐灭连续重复撞墙死循环 ✅
    - [x] 挂载 `VerificationGate` 事实门禁，拦截凭空捏造谎报 ✅
    - [x] 高保真异常透传（透传 `FileNotFoundError`、`SandboxError`） ✅
    - [x] 在 `schema.py` 与 `agent_loop.py` 补录 `generate_git_report`，打通 D10 日报闭环 ✅
    - [x] 提示词极致瘦身与做减法：剔除冗余负向规则，解除 7B 认知过载与保守循环 ✅
  - [x] **D14.3【4 大黄金验收用例端到端实机压测】**：✅
    - [x] 用例 1（多文件比对）：`plan.md` 与 `TODO.md` 差异总结（验证解除误杀） ✅
    - [x] 用例 2（文件缺失）：`not_exist.txt` 高保真异常 + 2 轮内优雅退出 ✅
    - [x] 用例 3（虚假完成拦截）：要求创建文件时触发真实性门禁与防环拦截 ✅
    - [x] 用例 4（全链路复合）：Git 日报提取 + Obsidian 自动无损同步 ✅
  - [x] **D14.4【第二阶段全面封板】**：更新 README 与 Git 提交，第二阶段正式收官 ✅

### 第三阶段：收口与 A/B 架构对照（轻量化推进，不追完美主义）
> **当前节奏原则**：`main` 分支已通过 28/28 实弹压测，作为稳定基线保留；`refactor/industrial-upgrade` 作为三层解耦 + 原生 Function Calling 实验分支，**暂不强行合并**，按最小步骤逐个补齐配套后再与 `main` 跑 A/B 对比。

- [x] **README 对齐真实进度**：同步 `main` 已实现的 ReAct / 沙箱 / Undo / 事实门禁 / 28项压测结果（完成于 11/27）
- [ ] **补齐 `refactor/industrial-upgrade` 核心配套（使其体验追平并超越 `main`）**：
  - [ ] **缺口 1（安全底线）**：在 `environment.py` 接入 `sandbox.py` 的 `validate_safe_path()`，补回路径穿越与敏感文件红线拦截
  - [ ] **缺口 2（防环与事实门禁）**：在 `agent.py` 接入 `harness.py` 的 `ActionLoopGuard` 与 `VerificationGate`
  - [ ] **缺口 3（工具对等）**：在 `environment.py` 的 `TOOL_REGISTRY` 补齐常用高频工具（`find_duplicates` / `write_file` / `undo` / `generate_git_report`），并修复 `BENCHMARK_REPORT.md` 指出的 `shutil.move` 跨盘符问题
  - [ ] **缺口 4（自动化回归）**：补一组不依赖 Ollama 的 Mock 单元测试（快速验证沙箱 / Undo / 门禁 / 调度），再用真机 Ollama 跑完 `main` vs `refactor` 的 A/B 对比数据

### 第四阶段：简历落地与春招实习准备（目标明年 2～4 月春招窗口）
- [ ] **提炼 `LocalDesk Agent` 简历段落**（突出：原生架构、安全沙箱、Undo 事务、事实门禁、28 项压测 + A/B 对比）
- [ ] **补齐 2 号经典后端底座项目**（如 FastAPI + MySQL + JWT 轻量看板 API，形成“AI Agent + 工程后端”双项目组合）
- [ ] **算法高频题 + 真实 JD 试投反馈**（用真实面试反馈替代刷焦虑帖）

> 🧊 **v2.0 冻结池（实习上岸前暂不展开，防止范围失控）**：3B/R1 多模型分级路由、Playwright 网页抓取、MCP Server 封装、分层长记忆、全量 RAG。
