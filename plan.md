# 🚀 LocalDesk Agent 核心突围战役：原生 ReAct 多步自主思考循环

> **制定时间**：2026-10-09  
> **预计耗时**：1 ～ 2 天（10/09 ～ 10/10 彻底攻坚）  
> **战略定位**：**撕下“单步动作路由器”的局限，让 LocalDesk 真正蜕变为能够自我规划、连续调用工具的自主智能体（Autonomous Agent）！**  
> **对齐方案**：`D:/dev/计划/04_项目攻坚_端侧Agent与大厂网关/02_项目一_LocalDesk端侧Agent重构升级方案.md`

---

## 一、 核心痛点与攻坚背景（为什么必须升级？）

目前我们的 Agent 已经拥有了强大的底层武器：
- `file_tools.py`（文件扫描、哈希查重、安全删除、文档安全读取）；
- `git_tools.py`（代码变更统计）；
- `schema.py`（Pydantic v2 安检）。

**但是，当前代码存在一个致命短板——它是一个“单步意图路由器（One-shot Dispatcher）”：**
```
用户提问 ➔ 模型做 1 次决策 ➔ Python 执行 1 个动作 ➔ 程序强制退出！
```

### 🔴 典型失败场景：
如果用户下达一个复合指令：
> *“帮我看看当前目录下有哪些文件，如果里面有 plan.md，读一下并告诉我写了什么”*

当前程序会彻底崩溃或只能执行一半：
- 它只能选择“扫描”，扫描完就退出了，根本没有下一步；
- 或者它凭空猜测去读文件，而不知道磁盘真实存在什么。

**只要给程序注入 `while` 循环，将工具执行结果作为 Observation（观察）反馈给模型记忆，它就能连续自主思考，彻底质变为工业级 Agent！**

---

## 二、 原生 ReAct 状态循环架构设计

```mermaid
flowchart TD
    User(["用户指令：复合任务"]) --> Init["初始化 messages 会话历史<br>[{'role': 'user', 'content': query}]"]
    Init --> Loop{"进入 while 循环<br>(step < max_steps)"}
    
    Loop --> LLM["🧠 调用本地 7B 模型推理 (携带当前全部 messages)"]
    
    LLM --> Decision{"模型返回结果类型"}
    
    Decision -->|A: 判定任务已完成 / 给出最终回答| FinalAns["🎉 输出最终结果，优雅退出循环"]
    
    Decision -->|B: 判定需要调用工具 (tool_call)| Exec["⚙️ 调度执行本地 Python 工具<br>(scan_dir / read_file / git_log / clean)"]
    
    Exec --> Obs["👀 捕获执行结果 (Observation)<br>（带防爆截断与异常捕获）"]
    
    Obs --> Append["📝 将观察结果追加进 messages 历史<br>[{'role': 'user', 'content': f'工具执行结果: {Obs}'}]"]
    
    Append -->|喂回模型记忆，启动下一轮思考| Loop
```

---

## 三、 本次战役 4 步实操任务清单

### 任务 1：统一工具协议与 Schema 规范
- 在 `schema.py` 中，定义标准的工具调用输出结构：
  ```python
  class ToolCallDecision(BaseModel):
      thought: str = Field(description="模型的思考过程（我当前看到了什么，下一步打算做什么）")
      action: Literal["scan_directory", "find_duplicates", "clean_duplicates", "read_file", "git_summary", "finish"]
      target_path: str = Field(default=".")
      final_answer: str = Field(default="", description="当 action 是 finish 时，填写的最终回复")
  ```

### 任务 2：重构 `agent_loop.py` 的执行引擎
- 将单次 `run_agent(user_query)` 升级为 **`while step < max_steps`** 循环控制；
- 维护一个全局状态列表 `messages: list[dict]`；
- 每次工具执行的结果（文件列表、文件内容、Git统计数据），作为下一轮的用户反馈追加进 `messages`。

### 任务 3：引入安全熔断机制（防死循环与 Token 爆炸）
- 设置 `max_steps = 5`（最多允许自主思考执行 5 轮，防止模型卡在死循环中狂耗电量）；
- 每次追加 Observation 时严格应用字符截断保护（不超过 2000 字符）。

### 任务 4：端到端复合任务真机验收
- 输入测试指令：
  > *“请帮我扫描当前目录，看看有没有以 .md 结尾的文件；如果存在 plan.md，把它读出来并用 3 点总结内容。”*
- **验收合格标志**：
  1. 第 1 轮：模型自主调用 `scan_directory`（过滤 `.md`）；
  2. 第 2 轮：模型自主识别到 `plan.md` 存在，调用 `read_file`；
  3. 第 3 轮：模型识别到内容已读出，action 选择 `finish`，输出条理清晰的 3 点总结！

---

## 四、 验收成功标志与求职价值

* 🏆 **技术亮点**：彻底摆脱 LangChain 依赖，用不到 150 行原生 Python 实现工业级 ReAct 循环。
* 💼 **面试杀手锏**：现场演示复合任务自主拆解、多轮工具调用与错误自愈，彻底碾压只会调现成库的普通应聘者！
