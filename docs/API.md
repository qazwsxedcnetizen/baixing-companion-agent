# HTTP 接口

聊天请求为 `POST /api/chat`，JSON 示例 `{"message":"你好"}`。响应为 text/event-stream，正文在 delta 事件，结束为 done。会话初始化返回历史记录、心情和语音设备状态。

| 方法 | 路径 | 处理函数 |
|---|---|---|

