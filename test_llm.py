# 虽然AI极具厉害,学会自己打代码也是强者


import requests


def ask_local_llm(prompt: str, model: str = "qwen2.5:7b") -> str:
    # ollama 本地开始的默认通信地址
    url = "http://localhost:11434/api/generate"

    payload = {
        "model": model,
        "prompt": prompt,
        "stream": False,  # 表示等待全部生成完毕后一次性返回
    }

    # 发送POST请求(数据包递给ollama),设置60秒防止卡死
    response = requests.post(url, json=payload, timeout=60)

    # 把服务端返回的 JSON 转为字典
    result_data = response.json()

    # 获取模型真正的回答
    return result_data.get("response", "")


if __name__ == "__main__":
    print("正在连接本地7b大模型,请等待....")
    my_question = (
        "你好!请用两句话告诉我,你作为电脑助手能为我做什么?比如:128 乘以 32 等于多少？"
    )

    # 调用写好函数
    answer = ask_local_llm(my_question)

    print("\n--- 回答 ---")
    print(answer)
