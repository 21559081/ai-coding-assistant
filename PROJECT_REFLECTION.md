# AI Coding Assistant — 项目复盘文档（面试用）

> 基于 AgentScope 2.0 + FastAPI + Streamlit 构建的 AI 编程助手

---

## 一、项目背景

这是一个个人学习项目，目标是从零搭建一个具备实际功能的 AI 编程助手，涵盖 Agent 框架接入、后端 API 开发、前端对话界面以及沙箱代码执行，全程独立完成，不依赖教程模板。

项目的核心意图不是产品落地，而是通过一个完整可运行的系统，把"LLM 应用开发"涉及的主要环节都走一遍，并在真实问题中理解各技术的局限性。

---

## 二、学到并实践了哪些技术

### 1. Agent 框架 — AgentScope 2.0

**学到的内容：**

AgentScope 是阿里巴巴开源的多 Agent 框架（2.0 版在架构上做了大幅重构）。核心概念包括：

- `Agent`：有名字、系统提示、绑定模型和工具的对话实体
- `FunctionTool / Toolkit`：把 Python 函数注册成 LLM 可调用的工具（Tool Use）
- `UserMsg / TextBlock`：AgentScope 2.0 的消息格式，与 OpenAI 的 `role/content` 结构有所不同
- `reply()` 与 `reply_stream()`：分别对应非流式和流式对话接口
- `ToolResponse`：工具函数的标准返回类型

**实践方式：**

在 `simple_agent.py` 中自己封装了 `CodingAssistantAgent` 类，手动注册了两个工具（`execute_python` 和 `analyze_code`），并通过工厂方法 `_build_model` 支持 OpenAI / DeepSeek / DashScope 三个提供方的切换，而不是直接 copy 框架示例。

---

### 2. 异步编程（async / await）

整个项目的 I/O 路径全部是异步的：

- FastAPI 的路由函数是 `async def`
- Agent 的 `chat()` 和 `chat_stream()` 是 async 方法
- 沙箱执行器使用 `asyncio.create_subprocess_exec` 而非阻塞的 `subprocess.run`
- 流式接口使用 `AsyncGenerator` 逐块 yield

**学到的关键点：**

`asyncio.wait_for` 用于给子进程加超时，超时后主动 `proc.kill()` 再 `await proc.wait()` 等待资源释放，不能直接 return，否则会产生僵尸进程。这个细节是踩坑之后才弄清楚的。

---

### 3. FastAPI 后端开发

**实践内容：**

- 用 `pydantic.BaseModel` 定义请求/响应的 schema，享受自动验证和 `/docs` 文档
- `lifespan` 上下文管理器替代已弃用的 `on_event("startup")`，在启动时预热 Agent
- `CORSMiddleware` 允许 Streamlit（`:8501`）跨域访问后端（`:8000`）
- 使用 `sse-starlette` 实现 SSE（Server-Sent Events）流式响应，`/chat/stream` 接口逐块返回 LLM 输出

**对 REST 设计的思考：**

`/chat` 和 `/chat/stream` 指向同一语义但返回格式不同，这是两个独立接口而非用参数区分，这样做的好处是调用方不需要关心流/非流的切换逻辑，直接选对应接口即可。

---

### 4. Streamlit 前端

**学到的内容：**

- `st.session_state` 是 Streamlit 在 rerun 之间保持状态的唯一方式，类似于 React 的 useState
- `st.chat_message` / `st.chat_input` 构建对话 UI，配合 session_state 管理对话历史
- Streamlit 每次用户交互都会**全页重新执行 Python 脚本**，理解这一点是避免重复渲染 bug 的前提
- 使用 `httpx.Client` 在 Streamlit 内调用 FastAPI，而非直接 import 后端模块，保持前后端解耦

---

### 5. Python AST 静态分析

在 `safe_executor.py` 和 `simple_agent.py` 中分别用到了 AST：

- `ast.parse(code, mode="exec")` 解析代码为语法树
- `ast.walk(tree)` 单次遍历所有节点，避免多次遍历的性能损耗
- 通过节点类型判断检测危险模式：
  - `ast.Call + ast.Name` → 拦截 `eval()`、`exec()` 等危险函数调用
  - `ast.Attribute` → 拦截 `.__class__`、`.__subclasses__()` 等逃逸链
  - `ast.Import / ast.ImportFrom` → 禁止任何 import 语句
- 在代码分析工具中检测函数长度、裸 `except:` 子句、TODO/FIXME 注释

**收获：** AST 分析是 Python 自省能力的集中体现，比正则匹配更可靠，不会被换行、注释或变量名拼写方式绕过（大部分情况下）。

---

### 6. 沙箱安全设计

设计思路是**纵深防御**（defense in depth），两道防线：

**第一道 — AST 静态检查（拦截明显危险代码）：**
在执行前扫描语法树，拒绝包含 `import`、`eval/exec`、`__class__` 链等危险构造的代码，这一步在同进程内完成，没有开销。

**第二道 — 子进程隔离（限制执行影响范围）：**
把代码写入临时文件，用 `sys.executable` 启动子进程执行，加超时控制，执行完后清理临时目录。即使第一道防线被绕过，损害也被限制在子进程内。

**学到的设计原则：** 任何单一机制都不可完全信任，安全设计应该假设每一层都可能失效。

---

### 7. 多 LLM 提供方适配

通过抽象工厂方法 `_build_model` 支持 OpenAI、DeepSeek、DashScope 三个提供方，切换只需修改 `.env`：

```python
# 选择不同提供方时，实例化对应的 Credential + ChatModel 组合
if provider == "openai":
    ...OpenAIChatModel(...)
elif provider == "deepseek":
    ...DeepSeekChatModel(...)
elif provider == "dashscope":
    ...DashScopeChatModel(...)
```

**额外实践：** OpenAI 兼容接口支持自定义 `base_url`，通过这个机制可以无缝切换到 vLLM、本地代理或其他 OpenAI 兼容的推理服务，只需改一个环境变量。

---

## 三、遇到的困难与解决方案

### 困难 1：AgentScope 2.0 的 API 不稳定，文档滞后

**现象：**
AgentScope 2.0 是正式版发布不久的大版本，很多示例代码还是 1.x 的写法，`import` 路径、类名、方法签名有较大差异。文档中的示例直接运行会报 `ImportError` 或 `AttributeError`。

**解决过程：**
放弃依赖文档，改为直接读 `site-packages/agentscope` 源码。用 IDE 的"跳转到定义"倒推出 `UserMsg`、`TextBlock`、`ToolResponse` 的正确位置和参数格式。关键突破是发现 2.0 版把消息内容从字符串改成了 `List[Block]` 结构，理解这一点后其他 API 就顺了。

**收获：** 学会了在文档不足时通过源码自救，同时养成了在测试 API 前先看一眼 `__init__.py` export 列表的习惯。

---

### 困难 2：沙箱方案的选型与推翻

**现象：**
最初打算用 `exec(code, {"__builtins__": _SAFE_BUILTINS})` 在同进程内执行用户代码，通过替换 `__builtins__` 限制可用函数。

测试时发现这个方案可以被绕过：
```python
# 通过对象链拿回完整 builtins
().__class__.__bases__[0].__subclasses__()
```
顺着 MRO 链可以找到任意已加载的类，进而拿到 `__globals__` 里的原始 `__builtins__`。

**解决过程：**
查阅了 Python 沙箱逃逸的相关资料（RestrictedPython、PyPy sandbox 等方案），结论是**单进程内无法做到真正的隔离**。改为子进程方案，同时加 AST 检查作为前置过滤，降低子进程被滥用的概率。

同时在 AST 检查中额外封锁 `__class__`、`__bases__`、`__subclasses__` 等属性访问，作为补充。

**收获：** 安全不是"能不能防"而是"防到哪一层"，要对自己方案的边界有清醒认识。

---

### 困难 3：SSE 流式响应与 Streamlit 的兼容性问题

**现象：**
`/chat/stream` 接口用 `curl --no-buffer` 测试时，LLM 输出能逐字符实时到达，完全正常。但在 Streamlit 里用 `httpx` 请求同一接口，却一直等到流结束才一次性显示所有内容——流式变成了"假流式"。

**排查过程：**
Streamlit 的渲染机制是"执行完一次完整脚本后统一渲染"，而 httpx 默认会缓冲响应体直到连接关闭。尝试用 `httpx.stream()` 上下文管理器逐行读取，但 Streamlit 的 `st.markdown` 在同一个执行周期内被多次调用时会重复渲染整个消息，导致页面闪烁。

**解决决策：**
Streamlit 对 SSE 的支持本身有局限（它更适合 WebSocket 或轮询），在不引入 `st.empty()` + 状态机的额外复杂度下，决定**前端暂时使用非流式的 `/chat` 接口**，流式接口保留在后端供其他客户端（curl、原生前端）使用。这是一个明确的"接受 trade-off"的决策，而不是被动放弃。

**收获：** 理解了 Streamlit 的执行模型，以及 SSE/WebSocket 在不同前端框架下的适配差异。

---

### 困难 4：Windows 下子进程结束后临时文件无法删除

**现象：**
在 macOS/Linux 上沙箱执行后临时目录能正常清理，但在 Windows 开发环境下 `shutil.rmtree` 偶尔抛出 `PermissionError`，提示文件正在被另一个进程使用。

**原因：**
Windows 文件系统在进程退出后不会立即释放文件句柄，子进程 returncode 为 0 并不意味着所有句柄都已关闭，可能有 Windows Defender 之类的进程在扫描临时文件。

**解决：**
在 `finally` 块里加 `ignore_errors=True` 参数，允许清理静默失败（临时文件本身无敏感信息，残留影响可忽略）。同时在注释里记录了这个平台差异，提醒生产环境换 Linux 部署。

---

### 困难 5：多提供方的 Credential API 不统一

**现象：**
切换 `LLM_PROVIDER=deepseek` 时，参照 OpenAI 的用法直接传参数，报 `TypeError: unexpected keyword argument`。每个提供方的 Credential 类参数命名和 ChatModel 的构造方式各不相同。

**解决：**
逐一看三个提供方的源码，发现差异主要在 Credential 的参数名（`api_key` vs `key` vs `secret`）和 ChatModel 是否需要单独传 `client_kwargs`。统一封装进 `_build_model` 工厂方法，调用方只需传 `provider` 字符串，内部屏蔽差异。

**收获：** 工厂模式在这种"多实现、相同接口"的场景下非常实用，让切换提供方的成本降到了修改一个环境变量。

---

## 四、现有不足（诚实的自我评估）

### 1. 对话是伪多轮（最核心的缺陷）

**现状：** 前端把最近 10 条消息拼成一段文字发给后端，Agent 每次 `reply()` 都是全新的无状态调用。

**具体影响：** 用户说"帮我在刚才那个函数里加一个参数校验"，Agent 看不到"刚才那个函数"，无法完成引用上文的操作。

**正确做法：** 应该在 `CodingAssistantAgent` 里维护一个 `history: list[Message]`，每次 `chat()` 时把历史一起传给 `reply()`，并在得到响应后 append 到 history 里。AgentScope 2.0 的 `Agent` 类本身支持 memory，我没有启用它。

---

### 2. 沙箱安全存在已知绕过

**现状：** AST 检查拦截显式危险调用，但无法防御：
- 通过字符串拼接规避名称检查：`getattr(builtins, 'ev'+'al')(...)`
- C 扩展模块内部的系统调用（AST 看不到 C 层）
- 已加载模块的引用链（如果某个安全函数内部有危险副作用）

**实际风险：** 在个人学习项目中可以接受，但如果是多用户服务，需要 Docker + seccomp 策略或使用专门的沙箱服务（如 Judge0）。

---

### 3. 全局单例 Agent 存在并发问题

**现状：** `main.py` 里 `_agent` 是全局变量，所有请求共享同一个实例。

**问题：** 如果 AgentScope Agent 内部有可变状态（如 memory、history），多用户并发时会相互污染。目前因为没启用 history，实际上还没踩到这个坑，但隐患存在。

**改进方向：** 每个请求创建独立 Agent 实例（较重），或用连接池 + 请求级别的 context 注入（较轻）。

---

### 4. 没有持久化

会话历史只存在 `st.session_state`（浏览器内存），刷新即消失。没有数据库存储，无法做历史回顾、跨设备同步或用于后续的数据分析。

---

### 5. 前端没用上流式接口

后端 `/chat/stream` SSE 接口已经实现并通过测试，但前端仍调用阻塞式 `/chat`，长回答需要等待全部生成完才显示。这是一个已知的体验缺陷，受限于 Streamlit 渲染模型，在当前技术选型下需要额外工程量解决。

---

## 五、如果继续迭代，会怎么做

| 优先级 | 方向 | 预期收益 |
|--------|------|----------|
| P0 | Agent 内部启用 History，实现真正多轮对话 | 修复最核心的功能缺陷 |
| P1 | 前端改用 SSE 流式接口（st.empty + delta 追加） | 显著改善长回答体验 |
| P2 | 每请求独立 Agent 实例或加锁 | 解决并发安全问题 |
| P3 | SQLite 存储会话历史 | 支持历史回顾 |
| P4 | Docker 容器替代子进程沙箱 | 达到生产级安全标准 |

---

## 六、总结

这个项目让我完整走了一遍"LLM 应用开发"的主要环节：Agent 框架接入 → 工具注册 → 后端 API → 前端交互 → 安全沙箱。比只看教程的收获更大的是：**每一个"看起来简单"的组件背后都有值得深挖的细节**——沙箱逃逸、SSE 与框架的兼容性、异步子进程的资源释放——这些是只有动手才会碰到的问题。

现有的不足我清楚知道在哪里、为什么存在、怎么解决，这比"做了一个完美但不理解的项目"更有价值。
