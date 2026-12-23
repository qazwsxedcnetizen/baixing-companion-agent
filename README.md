# 本地多模态对话与记忆管理系统

[![回归测试](https://github.com/qazwsxedcnetizen/baixing-companion-agent/actions/workflows/regression.yml/badge.svg?branch=main)](https://github.com/qazwsxedcnetizen/baixing-companion-agent/actions/workflows/regression.yml)

面向单用户桌面场景，支持流式文本、可选语音输入与合成、工具调用和跨会话记忆。服务端合并分片的工具参数，通过 SSE 返回增量文本。聊天窗口展示对话记录、角色状态和口型。白星是内置演示角色。

## 流式对话与故障恢复

用同一档案并发打开 10 条 SSE 请求，模拟上游在第一条回复中途抛出异常。实测返回 1 次脱敏错误和 9 次成功，全部收到 done。数据库保留 10 条用户输入、9 条完整回复，没有保存半截回复。单档案使用异步锁排队，测试验证了故障后的锁释放与消息归属。运行 `python tests/test_stream_recovery.py` 可单独复现。

### 本地模型延迟

用 llama.cpp 在 127.0.0.1:11434 启动 Qwen2.5-0.5B-Instruct，别名 qwen-lab，CPU 4 线程，上下文 4096，一个推理槽位。安装依赖后在根目录执行下列命令。未指定模型时使用固定输出，只检验管线。

~~~bash
python benchmark_stream.py --model qwen-lab --port 11434 -n 20
~~~

| 服务端阶段 | 中位数 | P95 |
| --- | ---: | ---: |
| 调用 run_turn 至首个非空文本增量 | 95.78 ms | 154.31 ms |
| 整轮完成，含写入临时记忆库 | 773.66 ms | 2150.90 ms |

Windows 本机顺序测试 20 个不同主题，允许模型复用提示词前缀缓存，每题独立临时库。首次预热首字耗时 **11.40 秒**，单列且仅预热时延长空闲超时至 90 秒。曾有一次冷启动超过默认 12 秒超时。正式轮次仍使用默认值。测量使用真实主模型和固定的情绪分类结果，关闭联网工具，不含浏览器渲染、TTS 或排队。服务端 INFO 日志另记录每次请求的状态、含排队的首字与总耗时，计时字段不记录正文。

<details><summary>桌面角色和动作演示</summary>

![演示角色窗口](docs/student.png)

[打开离线动作预览文件](desktop/打开白星连续动作.html)（下载仓库后用浏览器打开）。

</details>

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

按[安装与启动说明](docs/DEPLOYMENT.md)创建虚拟环境并完成配置。在根目录执行 `python run.py --browser`。 安装开发依赖后执行 `python run_checks.py`。本轮离线回归覆盖了流式故障、跨线程、重启及档案隔离。按 run_checks.py 的统计范围，Python 行覆盖率为 54%。

同一进程的多个窗口共享档案；多人服务需要认证和按用户路由记忆。笔记按字面匹配，近义表述可能漏召回。在线模型、真实麦克风、音频播放和长时间运行需单独联调。

[接口说明](docs/API.md) · [架构](docs/ARCHITECTURE.md) · [实际测试](docs/TEST_REPORT.md) · [审查记录](docs/AUDIT_REPORT.md) · [变更记录](CHANGELOG.md)
