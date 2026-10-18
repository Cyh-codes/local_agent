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
- [ ] **D14**：第二阶段功能全量联调与状态机验收

### 第三阶段：工作流固化与基准评测 (10/23 ～ 11/05)
- [ ] **D15**：轻量网页资讯/长文档抓取工作流
- [ ] **D16**：长文本摘要提炼与归档
- [ ] **D17**：构建 10 个典型评测用例与自动化回归测试 (Benchmark 数据沉淀)
- [ ] **D18**：Rich CLI 彩色终端交互美化
- [ ] **D19**：完善架构设计文档与 README 视频演示录制
- [ ] **D20**：核心功能封板 (`v1.0.0`)

### 第四阶段：求职交付、简历打磨与南昌投递 (11/06 ～ 11/20 决胜实习 Offer)
- [ ] **D21-D23**：提炼 Agent 简历核心亮点（ReAct 循环、Undo 事务、Pydantic 安检）
- [ ] **D24-D26**：协同过渡项目二（TaskFlow 看板 API），完成单页简历终稿
- [ ] **D27-D30**：南昌本地日常实习全渠道海投（Boss/实习僧），开展模拟面试对练
