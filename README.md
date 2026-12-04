# 白星 · 本机陪伴 Agent

[![回归测试](https://github.com/qazwsxedcnetizen/baixing-companion-agent/actions/workflows/regression.yml/badge.svg?branch=audit%2Fportfolio-20261201)](https://github.com/qazwsxedcnetizen/baixing-companion-agent/actions/workflows/regression.yml)

我用白星做本机中文陪聊。打开聊天窗口时能看到上一次的对话和角色状态，输入一句话后，文字随 SSE 事件逐段显示。短发学园模型在同一个窗口里响应动作和口型。

![新版短发学园默认窗口](docs/student.png)

[打开离线动作预览文件](desktop/打开白星连续动作.html)（下载仓库后用浏览器打开）。

## 实现与目录

每个进程服务一个本机档案。消息、状态和显式笔记保存在 SQLite，单连接的访问通过可重入锁串行化。同一进程的聊天回合共享异步锁。模型上下文取最近 25 轮，另按双字重合度选最多两条笔记。用户可以用“记住：我喜欢手冲咖啡”“查看记忆”“忘记编号：1”管理笔记。

**运行入口**　`run.py` 启动聊天，`server.py` 提供 API，`turn.py` 管理回合，`memory.py` 存储记忆。

**资源与测试**　`desktop/stage/student/` 包含模型及纹理，`tests/` 保存离线回归。

```mermaid
flowchart LR
  UI[浏览器 / WebView2] --> API[FastAPI]
  API --> T[回合与工具循环]
  T --> M[LangChain 模型]
  T --> DB[(SQLite)]
  API --> V[TTS / 可选 ASR]
  API -->|SSE| UI
```

## 业务流程

```mermaid
flowchart TD
  A[发消息] --> B{显式记忆指令?}
  B -->|是| C[保存 / 查看 / 删除笔记]
  B -->|否| D[近期对话 + 相关笔记]
  D --> E[流式模型回复与工具调用]
  E --> F[正文增量与停顿]
  F --> G[保存完整回复与心情]
```

## 在本机复现

按[安装与启动说明](docs/DEPLOYMENT.md)创建虚拟环境并完成配置。在根目录执行 `python run.py --browser`。 安装开发依赖后执行 `python run_checks.py`。253 项原有断言和 1 项跨线程、重启及档案隔离测试通过。Python 行覆盖率 55%。

同一进程的多个窗口共享档案；多人服务需要认证和按用户路由记忆。笔记按字面匹配，近义表述可能漏召回。在线模型、真实麦克风、音频播放和长时间运行需单独联调。

[接口说明](docs/API.md) · [架构](docs/ARCHITECTURE.md) · [实际测试](docs/TEST_REPORT.md) · [审查记录](docs/AUDIT_REPORT.md) · [变更记录](CHANGELOG.md)
