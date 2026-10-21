# LocalDesk Agent —— Ollama 本地模型极限压测与多模型分级协同指南

> 依据本地 RTX 4060 (8GB VRAM) 实测数据生成。  
> 完整评测报告与基准数据见：`D:/Temp/ollama/01_核心研报与蓝图/02_Ollama端侧大模型极限压力评测实战指南.md` 与 `D:/Temp/ollama/03_原始评测数据集/ollama_harness_comparison_results.json`。

## 🎯 核心结论与选型一览

1. **主力 Agent 调度核心**：立即将 `agent_loop.py` 和 `test_llm.py` 中的默认模型由 `qwen2.5:7b` 切换为 **`qwen2.5-coder:7b`**。
   - **理由**：实测 Pydantic JSON 遵循率 100%、10 工具精准识别 100%、代码生成 100%，速度高达 32.5 t/s，显存仅占 5.1GB，完全杜绝 Pydantic 安检拦截报错。
2. **极速意图路由器**：引入 **`qwen2.5:3b`** 作为快脑。
   - **理由**：生成速度 69.0 t/s，Prompt 处理 3365 t/s，意图分类单次仅需 200ms，显存极小 (~1.8GB)。
3. **长篇证据化日报总结官**：引入 **`qwen2.5:14b`** 负责异步日报生成。
   - **理由**：逻辑推演天花板，文字凝练度与架构洞察远超 7B。虽因 9GB 体积在 8GB 显存上触发 CPU+GPU 混合卸载使速度降至 9.3 t/s，但作为后台异步任务体验极佳。
4. **疑难排错与 CoT 思考链**：引入 **`deepseek-r1:7b`**。
   - **理由**：内置 `<think>` 深度反思链，在终端流式透出打字机效果，大幅提升交互观赏性与可解释性。
5. **安全防线警示**：去审查模型（如 `huihui_ai/qwen2.5-coder-abliterate:7b`）在测试中会放行高危删除命令，**必须严格保留项目的 Python 确定性沙箱与 HITL 确认机制**。

---

## 🚀 推荐即插即用代码接入示例

在 `D:\dev\local_agent` 中新建或引入多模型调度支持：

```python
# test_tiered.py
import requests

def call_local(model: str, prompt: str, temperature: float = 0.1) -> str:
    r = requests.post("http://127.0.0.1:11434/api/generate", json={
        "model": model,
        "prompt": prompt,
        "stream": False,
        "options": {"temperature": temperature}
    }, timeout=120)
    return r.json().get("response", "")

# 1. 快脑 200ms 路由 (3B)
route = call_local("qwen2.5:3b", "分类指令：帮我整理Downloads里的重复文件，输出类别[FILE_OP/GIT/CHAT]")
print("Route:", route.strip())

# 2. 主力 7B Coder 规划
decision = call_local("qwen2.5-coder:7b", "输出处理Downloads重复文件的严格JSON Action计划")
print("Coder Decision:", decision)
```
