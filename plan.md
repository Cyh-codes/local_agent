# 🚀 LocalDesk Agent 核心突围战役：D10 基于 Git 真实证据链的技术开发日报生成器

> **制定时间**：2026-10-13  
> **预计耗时**：1 天（10/13 今日重点攻坚）  
> **战略定位**：**彻底杜绝 LLM 编造虚假空话！利用真实的 Git 提交记录与 `--numstat` 代码行数变动量化证据，实现高可信、端到端的 Markdown 开发日报自动生成与持久化落盘！**  
> **对齐方案**：`D:/dev/计划/04_项目攻坚_端侧Agent与大厂网关/02_项目一_LocalDesk端侧Agent重构升级方案.md`

---

## 一、 核心痛点与攻坚背景（为什么做这项功能？）

### 🔴 传统痛点：
1. **工程师手写日报的痛苦**：每天下班前要费脑回忆改了哪些文件、写了哪些功能，容易遗漏细节或写成流水账；
2. **传统 AI 写日报的致命缺陷（虚假幻觉）**：如果没有给大模型喂入真实的数据证据，大模型会天马行空胡编不存在的功能和代码，在严谨的技术团队中毫无价值。

### 🟢 我们的解法（硬核“证据链驱动”）：
```
Git 仓库底层 (git log --numstat)
   ⬇️
git_tools.py 结构化证据聚合 (文件数/增删行数/Commit列表)
   ⬇️
report_generator.py 提示词注入 + 本地大模型深度分析提炼
   ⬇️
reports/daily_report_YYYY-MM-DD.md 自动格式化落盘
   ⬇️
ReAct Agent 一键自然语言自主调度 ("帮我根据今天的代码提交生成一份技术日报")
```

---

## 二、 架构设计与数据流图

```mermaid
flowchart TD
    User(["用户指令：'生成今天的技术开发日报'"]) --> Loop["Agent 多轮 ReAct 思考循环"]
    
    Loop --> Decision{"Action 决策判断"}
    
    Decision -->|调用 generate_daily_report| Tool["调度 report_generator.py"]
    
    Tool --> GitFetch["1. 提取今日 Git 提交与变更行数<br>(get_git_log_numstat)"]
    GitFetch --> Aggregate["2. 聚合量化事实<br>(aggregate_git_evidence)"]
    Aggregate --> LLMSummary["3. 呼叫本地 qwen2.5-coder:7b<br>按严谨技术模板提炼 Markdown 日报"]
    LLMSummary --> SaveDisk["4. 自动创建 reports/ 目录<br>保存为 daily_report_YYYY-MM-DD.md"]
    
    SaveDisk --> Obs["5. 返回 Observation: '日报已生成，路径: reports/...'"]
    Obs --> Loop
    Loop --> FinalAns["🎉 智能体完成汇报，打印日报摘要"]
```

---

## 三、 本次战役 4 步实操任务清单

### 任务 1：编写日报核心生成器模块 `report_generator.py`
- 调用 `git_tools.py` 提取今日（`since="today"`）的代码提交与变动行数；
- 容错防御：如果今日暂无提交，自动降级提取最近 3 次提交或提示用户；
- 组装包含真实量化指标（净增代码行数、涉及文件数、核心功能点）的专业 Prompt；
- 呼叫本地 `qwen2.5-coder:7b` 生成标准 Markdown 格式报告；
- 自动保存到 `reports/daily_report_YYYY-MM-DD.md`。

### 任务 2：扩展 `schema.py` 决策契约图纸
- 在 `ToolCallDecision.action` 的 `Literal` 白名单中，追加 `"generate_daily_report"`：
  ```python
  action: Literal[
      "scan_directory",
      "find_duplicates",
      "clean_duplicates",
      "read_file",
      "generate_daily_report",  # 👈 新增武器
      "finish"
  ]
  ```

### 任务 3：在 `agent_loop.py` 中挂载工具与更新提示词
- 在 `build_prompt` 的工具清单和守则中，添加 `generate_daily_report` 的说明；
- 在 `run_agent` 的 `if-elif` 工具派发分支中，挂载该函数并捕获环境观察反馈（Observation）。

### 任务 4：端到端真机验收
- 运行 `python .\agent_loop.py`，输入：
  > *“帮我分析今天（或最近）的代码提交，生成一份标准的技术开发日报并保存下来。”*
- **验收合格标志**：
  1. Agent 思考并自主选择 `generate_daily_report`；
  2. 真实抓取 Git 记录，LLM 生成结构化 Markdown；
  3. 本地成功生成 `reports/daily_report_2026-10-13.md`；
  4. Agent 成功识别落盘结果，调用 `finish` 完成闭环汇报！

---

## 四、 面试杀手锏与求职价值

* 💼 **真实研发效能工具**：不是玩具 Demo，而是真正能为开发团队节省 20 分钟/天的研发效能（DevOps / Eng Productivity）Agent。
* 🏆 **证据驱动与防幻觉**：向面试官阐述为什么很多 AI 应用无法落地，而你的项目通过**底层 CLI 捕获硬事实证据链 + 结构化防注入安检**，实现了工业级的输出确定性。
