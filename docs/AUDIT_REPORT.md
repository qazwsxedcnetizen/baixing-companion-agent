# 代码审查与整改

对照基线 `24c33d5a095fccea39a9e37e164c01d35453517d`。我检查了入口、配置、数据库访问、流式响应和核心流程，用测试库复核了结果。

| 优先级 | 核心位置 | 问题与处理 | 验证 |
|---|---|---|---|
| P1 | memory.py、server.py | 连接从其他线程访问时触发 ProgrammingError。允许跨线程使用，并用互斥锁保护数据库访问，应用退出时关闭自建连接。 | tests/test_memory_isolation.py、新版窗口启动 |
| P1 | server.py、turn.py | 回合共享状态需要有序更新。串行化同进程聊天回合，错误事件只返回提示和追踪号。 | tests/test_sse.py、test_turn.py |
| P2 | memory.py、turn.py | 超出近期窗口的信息缺少显式保存路径。增加可查询、删除并按相关性回填的笔记。 | 重启和删除测试 |
| P2 | run.py、desktop/stage/student | 发布入口缺少短发学园模型。接入模型、纹理和动作，并保留原桌宠入口。 | WebGL 动作画面及首页截图 |

## 仍需验证

同一进程的多个窗口共享档案；多人服务需要认证和按用户路由记忆。笔记按字面匹配，近义表述可能漏召回。在线模型、真实麦克风、音频播放和长时间运行需单独联调。

## 代码定位与版本对照

- 基线 [`server.py:232`](https://github.com/qazwsxedcnetizen/baixing-companion-agent/blob/24c33d5a095fccea39a9e37e164c01d35453517d/server.py#L232)　`except Exception as exc:  # noqa: BLE001 —— 合成失败不该影响聊天`
- 整改 [`server.py:301`](https://github.com/qazwsxedcnetizen/baixing-companion-agent/blob/audit/portfolio-20261201/server.py#L301)　`logging.getLogger(__name__).error("chat failed ref=%s type=%s", ref, type(exc).__name__)`
- 基线 [`run.py:106`](https://github.com/qazwsxedcnetizen/baixing-companion-agent/blob/24c33d5a095fccea39a9e37e164c01d35453517d/run.py#L106)　`full = "--full" in sys.argv`
- 整改 [`run.py:106`](https://github.com/qazwsxedcnetizen/baixing-companion-agent/blob/audit/portfolio-20261201/run.py#L106)　`full = "--pet" not in sys.argv or "--full" in sys.argv`
