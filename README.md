# 💻 AI Coding Assistant

基于 [AgentScope 2.0](https://github.com/modelscope/agentscope) 的 AI 编程助手，支持代码生成、代码解释和错误分析。

## ✨ 功能

- **✨ 生成代码** — 根据自然语言描述生成 Python 代码，包含类型注解和文档
- **📖 解释代码** — 对已有代码进行逐行/逐段解释，指出潜在问题
- **🔍 分析错误** — 分析错误信息并给出具体的修复建议
- **⚡ 沙箱执行** — （可选）在隔离环境中执行生成的代码并返回输出

## 🏗️ 技术栈

| 组件 | 技术 |
|------|------|
| 框架 | [AgentScope 2.0](https://github.com/modelscope/agentscope) |
| LLM | OpenAI / DeepSeek / 通义千问（可切换） |
| 后端 | FastAPI + SSE 流式响应 |
| 前端 | Streamlit 对话界面 |
| 沙箱 | AST 静态分析 + 子进程隔离执行 |

## 🚀 快速开始

### 前置要求

- Python ≥ 3.11
- 一个 LLM API Key（[DeepSeek](https://platform.deepseek.com/) / [OpenAI](https://platform.openai.com/) / [通义千问](https://dashscope.aliyun.com/)）

### 安装

```bash
# 克隆仓库
git clone https://github.com/21559081/ai-coding-assistant.git
cd ai-coding-assistant

# 安装依赖
pip install -r requirements.txt

# 配置环境变量
cp .env.example .env
# 编辑 .env 填入你的 API Key
```

### 运行

**终端 1 — 启动后端：**
```bash
uvicorn main:app --reload
```

**终端 2 — 启动前端：**
```bash
streamlit run app.py
```

打开 http://localhost:8501 即可使用。

### API 文档

后端启动后访问 http://localhost:8000/docs 查看交互式 API 文档。

## ⚙️ 配置

通过 `.env` 文件切换 LLM 提供方：

```dotenv
# 使用 DeepSeek
LLM_PROVIDER=deepseek
DEEPSEEK_API_KEY=sk-xxxxxxxxxxxx
LLM_MODEL=deepseek-chat

# 使用 OpenAI
# LLM_PROVIDER=openai
# OPENAI_API_KEY=sk-xxxxxxxxxxxx
# LLM_MODEL=gpt-4o

# 使用通义千问
# LLM_PROVIDER=dashscope
# DASHSCOPE_API_KEY=sk-xxxxxxxxxxxx
# LLM_MODEL=qwen-plus
```

## 📁 项目结构

```
ai-coding-assistant/
├── simple_agent.py      # AgentScope Agent + 工具注册
├── main.py              # FastAPI 后端 (/chat, /chat/stream, /health)
├── app.py               # Streamlit 前端界面
├── safe_executor.py     # 沙箱代码执行器
├── requirements.txt     # Python 依赖
├── .env.example         # 环境变量模板
└── .gitignore
```

## 🛡️ 安全说明

沙箱执行器通过以下措施保护主机安全：

- **AST 静态分析** — 在运行前拦截 `eval`/`exec`/`__import__`、`__class__` 链等危险模式
- **内置函数白名单** — 仅暴露安全的 Python 内置函数（排除 `getattr`/`type`/`eval` 等）
- **子进程隔离** — 在独立子进程中运行，带超时控制
- **自动清理** — 临时文件在执行后自动删除

> ⚠️ 注意：沙箱不能替代完整的容器级隔离。生产环境建议配合 Docker 使用。

## 📄 License

MIT
