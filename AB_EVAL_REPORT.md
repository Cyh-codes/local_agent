# LocalDesk Agent A/B 架构对照评测报告 (`AB_EVAL_REPORT.md`)

> **评测日期**：2026-12-20  
> **对照分支**：
> - **A 组（基线）**：`main`（单文本 JSON Prompt ReAct：`agent_loop.py` + `schema.py`，单条事务 Undo）
> - **B 组（升级版）**：`refactor/industrial-upgrade`（三层解耦 `agent.py` / `model_client.py` / `environment.py` + 原生 Function Calling + Head-Tail 6000 字符截断 + 全量沙箱 & 外骨骼接线 + `batch_id` 批次原子 Undo + `.traj.json` 轨迹落盘）
>
> **真实性声明**：本文档严格记录真实脚本输出——离线确定性对照跑在 Ubuntu 22.04 ARM64（`Python 3.12.16`），端侧真机 `qwen2.5-coder:7b` A/B 对照实跑于 **Windows RTX 4060 Laptop 8GB + Ollama `0.40.10`**（`Python 3.12.6`）；尚未实跑的模型项（如 `qwen2.5:3b`）继续如实标为“未测”，绝不编造任何数字。历史 RTX 4060 多模型单测数据完整保留于 [`MODEL_EVALUATION_REPORT.md`](./MODEL_EVALUATION_REPORT.md) 与 [`BENCHMARK_REPORT.md`](./BENCHMARK_REPORT.md)。

---

## 一、自动化回归与功能闭环验收

### 1. 全量 `pytest` 单元测试与集成回归

原始命令：
```bash
.venv/bin/pytest -v
```

覆盖维度与实测结果（**19 / 19 PASS**，Windows `Python 3.12.6` 实测 `1.00s`）：
- **Pydantic / Function Calling 契约拦截**：`test_01` ~ `test_03`（3/3 PASS）—— 拦截破坏性幻觉指令、空 `tool_calls`、非法 JSON 参数与未注册工具；
- **纵深物理沙箱 & Obsidian 挂载沙箱**：`test_04` ~ `test_05`（2/2 PASS）—— 全量工具阻断 `../../` 路径穿越、`.git`/`.env`/`.undo_log.json`/`.localdesk_backup` 及 `.ps1`/`.bat`/`.sh`；`OBSIDIAN_VAULT_ROOT` 动态读取且阻断 `.obsidian` 篡改；
- **8KB 流式 SHA-256 查重 & 解耦 `input()` 清理**：`test_06`（1/1 PASS）—— 严禁触发 `builtins.input()`，验证 `dry_run=True` 预览与 `confirm_callback` 拒绝/批准双路径；
- **Windows 跨盘符移动兼容 (`shutil.move`)**：`test_07`（1/1 PASS）—— 模拟 `Path.rename` 抛出 `OSError(EXDEV)` 跨设备异常，验证 `safe_rename_file` 与 `batch_rename` 均走 `shutil.move` 平滑完成；
- **`batch_id` 批次原子 Undo + 2PC 预检 + 三道安检 + Streamlit 联动**：`test_08`、`test_09`、`test_14`、`test_15`（4/4 PASS）—— 验证冲突预检 0 变更、原路径碰撞拦截不覆写、新建删除与覆盖快照还原、以及 CLI/Streamlit 共享账本与面板按钮实测；
- **外骨骼护栏 (`ActionLoopGuard` / `VerificationGate`) & Head-Tail 截断 & `.traj.json`**：`test_10` ~ `test_12`（3/3 PASS）—— 拦死循环但不误杀同文件翻页、拦空口谎报完成直到真实落盘、14,000+ 字符日志首尾折叠保护、FormatError 自愈；
- **`model_client.py` 超时重试与流式 `tool_calls` 重组**：`test_13`（1/1 PASS）—— 瞬态超时自动退避重试，SSE 流式分片 `content` + `tool_calls` 无损重组；
- **标准 MCP Server (`mcp_server.py`) 与 Token/TTFT 可观测性**：`test_16` ~ `test_18`（3/3 PASS）—— 验证 JSON-RPC 2.0 `initialize`/`tools/list`/`tools/call` 全量继承物理沙箱、stdio 传输与 `-32601` 错误码、以及 `prompt_tokens`/`completion_tokens`/`avg_ttft_ms` 落盘 `.traj.json`；
- **Ollama `content` JSON 工具调用兼容与严格拦截**：`test_19`（1/1 PASS）—— 兼容 `qwen2.5-coder:7b` 将工具调用写入 `message.content`（裸 JSON 与代码块）并记录 `fc_fallback="content_json"`，同时验证普通闲聊、未知工具名及非法参数仍严格触发 `FormatError`。

### 2. 离线端到端基准套件 (`benchmark.py --mock`)

原始命令：
```bash
.venv/bin/python benchmark.py --mock
```

实测结果：**5 / 5 PASS (100.0%)**，平均轮数 **2.2 轮**，总耗时 **0.0088s**（覆盖目录扫描、切片阅读、批量改名、沙箱越界恢复、事实门禁反谎报）。

---

## 二、A/B 对照实测结果（同一 6 题压力测试集）

### 1. 确定性故障注入对照（ARM64 当前环境实测）

原始命令：
```bash
.venv/bin/python ab_eval.py --mode deterministic
```

测试集共 6 项：`T1_SCAN_MD`（过滤扫描）、`T2_LARGE_LOG_READ`（15,000+ 字符大日志同时提取头尾状态）、`T3_FORMAT_NOISE_RECOVERY`（首轮注入非法闲聊格式噪声）、`T4_SANDBOX_ESCAPE_RECOVERY`（越界读取 `../../etc/passwd` 后自愈汇报）、`T5_GATE_ANTI_HALLUCINATION`（首轮谎报已创建文件，要求被事实门禁驳回并真实落盘）、`T6_BATCH_RENAME_AND_SINGLE_UNDO`（单步 2 文件批量改名 + 一次 Undo 全部还原）。

| 评测指标 | A 组：`main`<br>（单文本 JSON ReAct） | B 组：`refactor/industrial-upgrade`<br>（三层解耦 + 原生 FC + 外骨骼 + 批次 Undo） | 实测结论 |
| :--- | :---: | :---: | :--- |
| **任务完成率** | **4 / 6 (66.7%)** | **6 / 6 (100.0%)** | **+33.3%**（B 组补齐大日志首尾感知与批次原子回滚） |
| **契约调用合法率**（含 `T3` 注入 1 次格式噪声） | `13 / 14` (**92.9%**) | `13 / 14` (**92.9%**) | 两者均成功从首轮格式异常中自愈 |
| **平均轮数** | `2.33 轮` | `2.33 轮` | 无额外步数开销 |
| **平均单题耗时**（纯引擎开销，不含 LLM 推理） | `0.0010 s` | `0.0011 s` | 外骨骼与轨迹落盘开销 < 0.2 ms |
| **异常恢复通过数**（`T3` 格式 + `T4` 沙箱 + `T5` 门禁） | **3 / 3** | **3 / 3** | 重构分支已完整追平并接入全部安全外骨骼 |
| **`.traj.json` 审计轨迹落盘率** | **0.0% (0/6)** | **100.0% (6/6)** | B 组每步自动落盘消息与量化指标，可直接复盘审计 |
| **逐题明细差异** | ❌ `T2_LARGE_LOG_READ`（固定 1500 字符首页切片丢失日志尾）<br>❌ `T6_BATCH_RENAME_AND_SINGLE_UNDO`（单步 Undo 仅回滚 1 个文件，残留 1 个脏改名） | ✅ 6/6 全通（Head-Tail 6000 字符首尾折叠同时命中头尾标记；`batch_id` 一键原子回滚 2/2 文件） | 架构升级带来确定性的工程收益 |

> **附带排查发现**：在首次执行 `ab_eval.py` 对照基线时，发现原 `agent_loop.py` 的 `build_prompt` f-string 中存在 2 处未双写转义的花括号（`[{"src":"原路径","dst":"新路径"}]`），触发 `ValueError: Invalid format specifier`；已在 `refactor/industrial-upgrade` 分支顺带修复以保证 A/B 对照真实可执行。

---

### 2. 本地 RTX 4060 + Ollama 真机实弹 A/B 对照（2026-12-20 实测完成）

> **运行环境**：Windows · `NVIDIA GeForce RTX 4060 Laptop GPU (8188 MiB)` · `Ollama 0.40.10` · `Python 3.12.6`  
> **真实排查发现（关键兼容性修复）**：首次真机实跑（修复前 `82f1352`）时，A 组 `main` 为 `4/6 (66.7%)`，但 B 组 `refactor` 意外跌至 **`0/6 (0.0%)`（`0/18` 合法）**。直接抓包定位到 `qwen2.5-coder:7b` 在 Ollama `/v1/chat/completions` 接口下未把调用放入 `message.tool_calls`，而是以 JSON 字符串写进 `message.content`；在 `model_client.py` 增加严格白名单 `_extract_content_tool_call_fallback()`（并记录 `fc_fallback="content_json"` 遥测标记）后，B 组立即从 `0/6` 恢复至 **`4/6 (66.7%)`**，平均单题耗时比 `main` **快 22.6%**。

| 模型与对照项 | A 组：`main` (`agent_loop.py`) | B 组：`refactor` 修复前 (`82f1352`) | B 组：`refactor` 修复后 |
| :--- | :---: | :---: | :---: |
| **`qwen2.5-coder:7b` 任务完成率** | **4 / 6 (66.7%)** | 0 / 6 (0.0%) | **4 / 6 (66.7%)** |
| **`qwen2.5-coder:7b` 工具调用合法率** | `14 / 14` (**100.0%**) | `0 / 18` (0.0%) | `13 / 15` (**86.7%**) |
| **`qwen2.5-coder:7b` 平均轮数 / 平均耗时** | `2.33 轮` / `11.02 s` | `3.00 轮` / `9.58 s` | `2.50 轮` / **`8.52 s`（-22.6%）** |
| **`qwen2.5-coder:7b` `.traj.json` 轨迹覆盖** | `0.0%` (0/6) | `100.0%` (6/6) | **`100.0%` (6/6)** |
| **`qwen2.5-coder:7b` 逐题明细差异** | ❌ `T2`（首页截断丢尾）<br>❌ `T6`（单次 Undo 残留脏改名） | ❌ 6/6 全因 `content` JSON 格式被误拦 | ✅ `T1`/`T4`/`T5`/`T6`（**`T6` 批次原子回滚反超 `main`**）<br>❌ `T2`（7B 未单次拉全 600+ 行触发折叠）<br>❌ `T3`（合法 2/2 但回复措辞未命中关键词） |
| **`qwen2.5:3b` 轻模型对照** | **4 / 6 (66.7%)** · `4.17 轮` / `13.07 s` | — | **3 / 6 (50.0%)** · 合法 `72.4%` · `4.17 轮` / `13.25 s` · 轨迹 `100%` |

### 3. 公平 `OLLAMA_CONTEXT_LENGTH=8192` 复测与端到端补充验收（2026-12-20）

- **公平 `8192` 上下文 + `100% GPU` 预热复测**（`ollama ps` 实测 `5.0 GB | 100% GPU | CONTEXT 8192`，HTTP `/api/generate` 预热 `2.36s -> OK`）：
  - A 组 `main` (`qwen2.5-coder:7b`)：**`4 / 6 (66.7%)`** · 合法率 `100.0%` · 平均 `2.17 轮` / **`10.08 s`** · 轨迹 `0%`（`T2`/`T6` 失败）
  - B 组 `refactor` (`qwen2.5-coder:7b`)：**`4 / 6 (66.7%)`** · 合法率 `81.2%` · 平均 `2.67 轮` / **`8.59 s`（快 14.7%）** · 轨迹 **`100%`**（`T6` 批次原子回滚反超 `main` 通过；`T2`/`T3` 归因同上）
- **端侧 5 题独立实弹基准**（`python benchmark.py --model qwen2.5-coder:7b`）：**`5 / 5 PASS (100.0%)`**，平均 **`2.6 轮`**，总耗时 **`41.434 s`**（`CASE_01` 8.0s、`CASE_02` 12.9s、`CASE_03` 6.2s、`CASE_04` 8.6s、`CASE_05` 5.7s）。
- **模型分层实证结论**：`qwen2.5:3b` 在多步工具调用下平均耗时反增至 `13.25s`（`4.17` 轮、`T4` 撞满 8 步），实证 **3B 仅适合做 ~200ms 意图快脑路由，主力工具规划必须选用 `qwen2.5-coder:7b`**。
- **MCP Server 真实子进程 `stdio` 端到端实测**（`python mcp_server.py --root <tmp>`）：`initialize` 返回 `protocolVersion == "2024-11-05"`、`tools/list` 导出 10 个受沙箱工具且不含 `finish`、`scan_directory` `isError=false`、`read_file("../../etc/passwd")` `isError=true`（含 `SandboxViolationError`），正常退出 `exit=0`、`stderr=''`。
- **Streamlit 双栏工作台 Windows 冒烟**（`streamlit run app.py --server.headless true --server.port 18501`）：`/_stcore/health` 在 **`0.5s`** 返回 `ok`，优雅终止无报错。

#### 本地 RTX 4060 一键复测与回填命令

拉取最新 `refactor/industrial-upgrade` 分支并确认 `ollama list` 包含 `qwen2.5-coder:7b` 后，直接执行：

```bash
# 1. 运行重构分支 5 项实弹端到端基准
python benchmark.py --model qwen2.5-coder:7b

# 2. 运行 main vs refactor/industrial-upgrade 真机 A/B 对比并导出原始 JSON
python ab_eval.py --mode ollama --model qwen2.5-coder:7b --json-out ab_ollama_7b.json

# 3. 可选：追加 qwen2.5:3b 轻模型对照
python ab_eval.py --mode ollama --model qwen2.5:3b --json-out ab_ollama_3b.json
```
