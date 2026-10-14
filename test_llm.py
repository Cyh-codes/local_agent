# 虽然AI极具厉害,学会自己打代码也是强者


import requests


def ask_local_llm(prompt: str, model: str = "qwen2.5-coder:7b") -> str:
    # ollama 本地开始的默认通信地址
    url = "http://localhost:11434/api/generate"

    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,  # 表示等待全部生成完毕后一次性返回
        "options": {"num_ctx": 8192, "temperature": 0.1},
    }

    # 发送POST请求(数据包递给ollama),设置60秒防止卡死
    response = requests.post(url, json=payload, timeout=600)

    # 把服务端返回的 JSON 转为字典
    result_data = response.json()

    # 获取模型真正的回答
    return result_data.get("response", "")


if __name__ == "__main__":
    print("正在连接本地7b大模型,请等待....")
    my_question = """
    你是一个意图识别引擎。
    请分析用户的这句话："帮我把桌面的 5 张发票和 2 个报销单移动到财务文件夹"。

    你必须且只能输出严格的 JSON 格式，包含以下三个字段：
    {
        "action": "动作名称(例如 move/delete/scan)",
        "source": "来源位置",
        "items": ["要处理的事物列表"]
    }
    注意：不要输出任何多余的开场白、解释或问候语！
    """

    # 调用写好函数
    answer = ask_local_llm(my_question)

    print("\n--- 回答 ---")
    print(answer)
