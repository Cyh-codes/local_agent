# 🛡️ LocalDesk Agent 下一步攻坚计划：安全刹车系统 (HITL + 回收站)

> 📌 **状态（2026-10-08）**：本文档所有任务**均已完成**（HITL 确认 + `send2trash` 回收站 + 文档安全读取闭环，见文末第五节）。
> 本文档作为**历史计划存档**保留，不再更新。**当前进度与后续排期请看 [`TODO.md`](./TODO.md)。**

> **制定时间**：2026-09-20 上午  
> **预计耗时**：30 ～ 45 分钟（下午完成）  
> **对应规划**：`LocalDesk_Agent.md` 中的 **D5 (扩展: 安全回收)** 与 **D12 (沙箱与 HITL 人工确认)**

---

## 一、为什么要做这个？（核心背景与痛点）

目前我们的 Agent 已经能够精准找出电脑里的重复文件，但如果用户下达指令：
> *“帮我把这些重复的文件清理掉，每组只保留一份原件！”*

**绝对不能让程序直接调用 `os.remove()` 物理粉碎文件！**
- 万一大模型选错了文件、万一路径判断失误，用户的真实代码和数据就会永远丢失！
- 大厂 AI 架构的核心壁垒是 **“可信与受控”**，必须在写操作前设置两道安全防线。

---

## 二、核心安全防线设计（原理拆解）

```mermaid
flowchart TD
    User(["用户指令：请求清理重复文件"]) --> Decision["大模型决策：clean_duplicates"]
    
    Decision --> Diff["第一道防线：差异预览 (Diff Preview)<br>• 自动规划：第 1 个作为原件【保留】<br>• 其余所有副本标记为【清理】<br>• 在终端打印清晰对比清单，绝不擅自行动"]
    
    Diff --> HITL{"第二道防线：人工确认 (HITL)<br>程序彻底暂停，询问：<br>确认将上述副本移入回收站吗？(y/n)"}
    
    HITL -- "输入 y (确认)" --> Trash["第三道防线：安全回收站 (send2trash)<br>调用 Windows 底层 API 移入桌面垃圾桶，随时可还原"]
    HITL -- "输入 n 或回车 (取消)" --> Abort(["终止操作：文件原封不动保留"])
    
    Trash --> Done(["清理完成，输出处理报告"])
```

---

## 三、下午实战任务清单（步步为营）

### 任务 1：安装并认识 `send2trash` 依赖 ✅ [已完成]
- **操作**：在 `.venv` 环境中安装：
  ```powershell
  python -m pip install send2trash
  ```
- **原理**：它是跨平台的回收站操作库。在 Windows 下它会调用系统的 `SHFileOperationW` API，把文件安全丢进桌面回收站，而不是直接在磁盘上清空扇区。

---

### 任务 2：在 `file_tools.py` 中增加两把安全武器 ✅ [已完成]
1. **武器一：`safe_delete_file(file_path: str) -> bool`**
   - 接收一个文件路径，调用 `send2trash` 安全丢入回收站；
   - 包含异常捕获（防止文件正被其他软件占用）。
2. **武器二：`preview_and_clean_duplicates(duplicates: dict)`**
   - 遍历查重字典：每组重复文件中，把**第 1 个文件标为“保留原件”**，后面的文件标为**“待清理副本”**；
   - 终端打印清单；
   - **HITL 机制**：`confirm = input("⚠️ 确认移入回收站吗？(y/n): ")`；
   - 只有用户敲 `y`，才调用 `safe_delete_file` 执行清理！

---

### 任务 3：在 `schema.py` 扩充动作白名单 ✅ [已完成]
- 在 `AgentDecision` 的 `Literal` 中增加新动作：
  ```python
  action: Literal["scan_directory", "find_duplicates", "clean_duplicates", "chat"]
  ```

---

### 任务 4：在 `agent_loop.py` 串联完整闭环 ✅ [已完成]
- 当用户说：“帮我清理重复文件”或“把重复的删掉”；
- 模型做出决策：`clean_duplicates`；
- 调度中心调用查重 $\rightarrow$ 弹出差异预览 $\rightarrow$ 等待人类按 `y` $\rightarrow$ 移入回收站！

---

## 四、下午验收标准（成功标志）

- [x] 1. 制造两个测试文件（`test_1.txt` 和 `test_2.txt`，内容相同）；
- [x] 2. 告诉管家：*“帮我清理重复文件”*；
- [x] 3. 终端清晰列出：
   - 🟢 保留: `test_1.txt`
   - 🔴 移入回收站: `test_2.txt`
- [x] 4. 终端弹出确认提示，敲 `y` 后，在 **Windows 桌面回收站** 里亲眼看到 `test_2.txt` 躺在里面，随时可以右键“还原”！
- [x] 5. 成功验证 HITL 拦截机制（敲 `n` 成功中止操作，避免环境误删）。

---

## 五、新增里程碑：D6 文档安全读取与两阶段总结闭环 ✅ [已全部达成]

- [x] **武器扩展**：`file_tools.py` 新增 `read_file_content`（UTF-8/GBK 双重降级 + 2000 字符上下文防爆截断）。
- [x] **安检升级**：`schema.py` 扩充 `read_file` 动作与目标路径支持。
- [x] **Agent 闭环**：`agent_loop.py` 实现“意图解析 $\rightarrow$ 提取文件 $\rightarrow$ 喂回大模型 $\rightarrow$ 智能总结输出”两阶段工具增强回路。
- [x] **真机验收**：端到端成功解析指令 *“读一读我的plan.md,给出总结”*，并稳定输出条理清晰的结构化总结报告！
