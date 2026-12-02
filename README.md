# 白星 · 陪伴 Agent

我用 FastAPI、LangChain 和 SQLite 做了一个有角色设定、能记住近期对话的本机陪伴助手。它通过 SSE 逐段返回回答，根据对话事件调整心情和界面，并支持文字转语音。聊天逻辑可以注入替代模型，方便离线测试。

![短发学园客户端实拍](docs/student.png)

默认窗口与浏览器首页使用短发学园 Cubism 模型。无需密钥预览动作时，用浏览器打开 `desktop/打开白星连续动作.html`。早期桌宠保留在 `--pet` 模式。

## 在 Windows 本机运行

我使用 Python 3.13 验证。打开 PowerShell，在仓库根目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

在本机的 `.env` 填写自己的 `DEEPSEEK_API_KEY`，并核对服务地址和可用模型名称。执行 `.\.venv\Scripts\python run.py --full --browser` 打开浏览器聊天界面。桌面立绘版可运行 `.\.venv\Scripts\python desktop\launch.pyw`，需要 Windows WebView2。语音输入另需 `faster-whisper`、`sounddevice` 以及录音设备；大模型文件可以通过 `ASR_MODEL_DIR` 指向 F 盘。

我把发布版的用户资料设成空白示例。第一次运行会在本机建立记忆库。开发和验收过程见 [开发报告](开发报告.md)。

## 回归测试

在根目录运行以下命令，可复现十组离线回归。另有 `tests/test_appraise.py` 包含真实模型分类，运行它会调用外部服务。

```powershell
$env:PYTHONUTF8 = '1'
Get-ChildItem tests\test_*.py | Where-Object Name -ne 'test_appraise.py' | ForEach-Object {
    & .\.venv\Scripts\python $_.FullName
    if ($LASTEXITCODE) { throw $_.Name }
}
```
