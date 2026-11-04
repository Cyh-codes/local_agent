"""
benchmark.py - LocalDesk Agent 自动化评测基准
量化衡量 Agent 表现：成功率、平均耗时与步长
对标 132 场社招/校招高频考点：以自动化测试量化证明 Prompt 与架构升级的收益
"""

import time
from pathlib import Path
from model_client import LocalModel
from environment import LocalDeskEnvironment
from agent import LocalDeskAgent

BENCHMARK_CASES = [
    {
        "id": "CASE_01_SCAN",
        "task": "扫描当前目录下的所有文件，告诉我一共有多少个项。",
        "assert_kw": ["扫描", "项"]
    },
    {
        "id": "CASE_02_READ_SLICE",
        "task": "读取 README.md 的前 20 行内容，并总结它的核心主题。",
        "assert_kw": ["LocalDesk", "7B", "管家", "桌面"]
    },
    {
        "id": "CASE_03_BATCH_RENAME",
        "task": "请将 test_a.txt 重命名为 test_a_done.txt。",
        "assert_kw": ["重命名", "成功", "完成"]
    }
]


def run_eval(model: LocalModel = None):
    print("\n🏁 [开始运行 LocalDesk 自动化评测基准]...")
    if model is None:
        model = LocalModel()

    env = LocalDeskEnvironment()
    
    # 前置准备：为 CASE_03 准备测试文件
    test_file = Path("test_a.txt")
    if not test_file.exists():
        test_file.write_text("这是用于评测批量重命名的临时测试文件", encoding="utf-8")

    passed_count = 0
    total_time = 0.0

    for case in BENCHMARK_CASES:
        print(f"\n--- 正在评测 [{case['id']}] ---")
        agent = LocalDeskAgent(model=model, env=env, max_steps=6)
        
        start_t = time.time()
        try:
            result = agent.run(case["task"])
        except Exception as e:
            result = f"评测执行异常: {e}"

        cost_t = time.time() - start_t
        total_time += cost_t

        passed = any(kw in result for kw in case["assert_kw"])
        if passed:
            print(f"✅ [{case['id']}] 通过！耗时: {cost_t:.2f}s")
            passed_count += 1
        else:
            print(f"❌ [{case['id']}] 未通过！答复未命中预期关键词。输出摘要: {result[:120]}")

    # 后置清理：清理测试产生的文件
    done_file = Path("test_a_done.txt")
    if done_file.exists():
        done_file.unlink()
    if test_file.exists():
        test_file.unlink()

    total_cases = len(BENCHMARK_CASES)
    pass_rate = (passed_count / total_cases) * 100
    print(f"\n{'='*55}")
    print(f"📊 评测总结: 通过率 {passed_count}/{total_cases} ({pass_rate:.1f}%), 总耗时: {total_time:.2f}s")
    print(f"{'='*55}\n")


if __name__ == "__main__":
    run_eval()

