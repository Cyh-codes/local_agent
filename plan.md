# 🚀 LocalDesk Agent 核心突围战役：D11 操作日志记录与一键撤销回滚机制 (Undo - 事务安全核心杀手锏)

> **制定时间**：2026-10-13  
> **预计耗时**：1 天（D11 专项攻坚）  
> **战略定位**：**彻底攻克端侧 Agent 破坏性操作的安全信任屏障！构建类似数据库 WAL（Write-Ahead Logging）与操作系统撤销机制的原子事务日志与一键 Undo 恢复中枢！**  
> **对齐方案**：`D:/dev/计划/04_项目攻坚_端侧Agent与大厂网关/02_项目一_LocalDesk端侧Agent重构升级方案.md` 与 `LocalDesk_Agent.md`

---

## 一、 核心痛点与攻坚背景（为什么做这项功能？）

### 🔴 传统痛点（为什么用户不敢放心使用桌面 Agent？）：
1. **破坏性写操作的失控恐慌**：桌面 Agent 具备重命名、移动、分类和删除文件的能力。一旦模型产生幻觉，误移或批量误重命名了几十个重要文件，用户将面临灾难性后果；
2. **缺乏状态恢复手段**：普通脚本或初级 Agent 执行完文件写操作后即“落子无悔”，缺乏版本状态与逆向操作记录，无法实现原子撤销；
3. **面试关键区分度**：初级开发者只能演示简单的“文件重命名脚本”，而具备资深工程意识的开发者会设计**安全事务保护、逆向补偿动作（Compensating Action）与审计日志**。

### 🟢 我们的解法（原子事务日志 + 逆向补偿 Undo）：
```
Agent 执行文件写操作 (如重命名/移动)
   ⬇️
事务前置校验 ➔ 构造逆向动作 (Reverse Action) 元数据
   ⬇️
追加写入本地原子日志 (.undo_log.json / undo_history)
   ⬇️
执行真实磁盘操作 (pathlib.Path.rename)
   ⬇️
用户/智能体触发 "帮我撤销刚才的操作" (Undo)
   ⬇️
undo_manager.py 弹出栈顶事务 ➔ 逆向补偿恢复 ➔ 更新日志
```

---

## 二、 架构设计与数据流图

```mermaid
flowchart TD
    subgraph Execution ["⚙️ 1. 事务拦截与操作落盘"]
        Action["Agent 或用户触发写操作<br>(例如: 重命名 a.txt -> b.txt)"]
        TxRecord["构造事务元数据<br>{tx_id, type='rename', src, dst, timestamp}"]
        LogSave["写入持久化栈: .undo_log.json"]
        DiskOp["物理文件执行安全移动/重命名"]
        
        Action --> TxRecord --> LogSave --> DiskOp
    end

    subgraph Rollback ["🔄 2. 原子 Undo 撤销与回滚"]
        UserUndo(["用户指令: '刚才整理错了，帮我撤销回滚'"]) --> AgentLoop["ReAct 循环识别意图"]
        AgentLoop --> ToolCall["调用 tool_undo_operation()"]
        ToolCall --> PopTx["弹出栈顶最近一条事务"]
        
        PopTx --> Check{"目标路径冲突检测"}
        Check -->|无冲突| ReverseExec["逆向执行补偿动作<br>(将 b.txt 移回 a.txt)"]
        Check -->|目标已被占用/源文件丢失| SafeFail["抛出安全异常 / 保护现场"]
        
        ReverseExec --> UpdateLog["更新事务日志状态为 'rolled_back'"]
        UpdateLog --> Feedback["返回 Observation: '成功撤销第 tx_id 号操作'"]
        SafeFail --> Feedback
    end

    style Execution fill:#e8f5e9,stroke:#2e7d32,stroke-width:1.5px
    style Rollback fill:#e1f5fe,stroke:#0288d1,stroke-width:1.5px
    style Check fill:#fff3e0,stroke:#f57c00,stroke-width:1.5px
```

---

## 三、 本次战役 4 步实操任务清单（骨架填空与手敲节奏）

### 任务 1：设计事务模型与日志中枢 `undo_manager.py`
- 定义结构化事务字典 / Pydantic 模型 `TransactionRecord`：
  - `tx_id`: 唯一事务流水号（如 UUID 或时间戳递增）；
  - `action_type`: `"rename"` | `"move"` | `"batch_move"`；
  - `forward_payload`: 正向操作参数（`{"src": "...", "dst": "..."}`）；
  - `reverse_payload`: 逆向补偿参数（`{"src": "...", "dst": "..."}`）；
  - `timestamp`: 操作记录时间；
  - `status`: `"committed"` | `"rolled_back"`。
- 实现 `log_transaction(tx: dict)`：将事务追加保存到当前或指定目录下的 `.undo_log.json`。
- 实现 `get_last_transaction()`：获取栈顶最近一次有效事务。

### 任务 2：实现核心回滚引擎 `undo_last_operation(steps: int = 1)`
- 读取 `.undo_log.json` 中最后 $N$ 次已提交且未回滚的事务；
- **防御性安检（Safety Checks）**：
  - 检查逆向源文件是否存在（是否已被外界误删或移动）；
  - 检查逆向目标位置是否已有同名文件碰撞（防止覆盖其他新文件）；
- 执行物理逆向还原（`shutil.move` / `path.rename`）；
- 标记该事务已回滚，并持久化回盘。

### 任务 3：在 `file_tools.py` 与 Agent 决策体系挂载 Undo
- 在 `file_tools.py` 中封装受保护的安全重命名/移动函数（自动记录事务）；
- 在 `schema.py` 的 `ToolCallDecision.action` 增加 `"undo"` 动作；
- 在 `agent_loop.py` 的提示词与分发器中挂载 `"undo"`，使 Agent 能够理解“撤销刚才的重命名”、“回滚刚才的操作”。

### 任务 4：端到端真机验收
- **场景测试**：
  1. 创建临时测试文件 `test_draft.txt`；
  2. 运行 Agent 命令：*“把 test_draft.txt 重命名为 test_archived.txt”*；
  3. 观察磁盘文件变动及 `.undo_log.json` 生成；
  4. 紧接着下达指令：*“刚才改错了，撤销上一次操作”*；
  5. **验收合格标志**：`test_archived.txt` 100% 自动还原为 `test_draft.txt`，日志标记为已回滚，控制台输出清晰的审计反馈。

---

## 四、 面试杀手锏与求职价值

* 💼 **工业级事务安全性**：在面试时向面试官阐述，普通写脚本的开发者不具备“容灾意识”，而你的 LocalDesk Agent 引入了**逆向补偿事务日志（Compensating Transaction Log）**，无论模型怎么折腾，用户永远拥有一键后悔药；
* 🏆 **对标现代生产工具**：Anthropic Claude Code、Cursor 等一线开发工具均将 Checkpoint / Undo 列为核心基础设施，这一特性能直接体现你超越应届生水平的工程成熟度与防御式编程素养。

---

# 🛡️ LocalDesk Agent 核心突围战役：D12 沙箱目录限制与危险指令拦截加固 (安全红线)

> **完成时间**：2026-10-16  
> **状态**：**已由开发者亲自手敲全量攻坚收官** ✅  
> **核心产物**：`sandbox.py`、`file_tools.py`（沙箱安检注入）、`agent_loop.py`（安全红线拦截与 ReAct 自愈）

### 战役亮点（面试答辩加分项）：
1. **物理路径绝对囚禁**：基于 `Path.resolve()` 与 `is_relative_to(SANDBOX_ROOT)` 彻底切断任何通过 `../` 路径穿越跳出工作区的可能；
2. **敏感资产与日志保护**：禁止任何针对 `.git/`、`.venv/`、`__pycache__/` 以及核心底层事务状态 `.undo_log.json` 的触碰与破坏；
3. **高危扩展名防御**：拦截任何试图将普通文件重命名或伪装为 `.exe`、`.bat`、`.ps1`、`.sh` 等可执行脚本的动作；
4. **异常自愈观察反馈**：沙箱安全异常不崩溃（Zero-Crash），转化为 `[安全安检红线拦截]` 观察结果喂回 ReAct 记忆，驱动 Agent 在下一轮思考中自主修正路径。

---

## 🎯 下一站战役预告：D13 Obsidian 本地笔记 Vault 自动写入与关联
- 目标：将 Agent 的分析产物（如查重报告、技术日报、代码审计结果）结构化同步注入本地 Obsidian 知识库，打通双链与标签，打造个人数字外脑。
