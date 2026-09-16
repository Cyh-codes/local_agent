# LocalDesk Agent —— 端侧 7B 个人电脑自动化助手

> 面向本地隐私场景的轻量级端侧自动化 Agent，解决日常文件混乱、工作复盘耗时与信息碎片化问题。  
> **核心特色**：纯离线运行、确定性算法防幻觉、具备「差异预览 + 一键撤销」安全机制。

[![Python](https://img.shields.io/badge/Python-3.11%2B-blue)](https://www.python.org/)
[![Model](https://img.shields.io/badge/Local%20LLM-Qwen2.5--7B--Instruct-green)](https://ollama.com/)
[![License](https://img.shields.io/badge/License-MIT-black)](LICENSE)

---

## 项目背景与解决的痛点

在日常学习与开发中，电脑常面临以下痛点：
* **下载目录混乱堆积**：命名随意、存在大量副本与同名文件，人工手动整理耗时且枯燥。
* **工作复盘碎片化**：每天写了哪些代码、改了哪些文件散落在各个仓库中，整理日报繁琐。
* **隐私顾虑**：个人笔记、本地代码和求职简历等敏感数据，不便直接上传给公有云商用 API。

LocalDesk Agent 基于端侧 7B 小模型结合 Python 确定性工具链，实现了一个离线可用、操作可逆、结果可溯源的桌面管理中枢。

---

## 核心功能

* **智能文件管家**：自动扫描杂乱目录，通过 SHA-256 分块查重与相似度匹配，生成规范的重命名与归档方案。
* **安全事务机制 (Undo)**：所有改动前在终端输出 Diff 预览，人工确认后才执行；同时生成原子回滚日志，支持一键撤销（Undo）[cite: 1]。
* **证据驱动的日报生成**：自动抽取本地 Git commit 及修改行数（`--numstat`），聚合后由本地模型生成带有真实提交 Hash 的 Markdown 学习/工作简报，并同步至 Obsidian 笔记库[cite: 1]。
* **定点网页资讯抓取**：利用 Playwright 定点采集固定技术周刊文章，本地生成核心摘要，防止页面结构变更导致的异常[cite: 1]。

---

## 技术架构
