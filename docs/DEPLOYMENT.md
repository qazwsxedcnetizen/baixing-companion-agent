# 本地多模态对话与记忆管理系统 · 本机部署


我使用 Python 3.13 验证。打开 PowerShell，在仓库根目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
Copy-Item .env.example .env
```

在本机的 `.env` 填写自己的 `DEEPSEEK_API_KEY`，并核对服务地址和可用模型名称。执行 `.\.venv\Scripts\python run.py --full --browser` 打开浏览器聊天界面。桌面立绘版可运行 `.\.venv\Scripts\python desktop\launch.pyw`，需要 Windows WebView2。语音输入另需 `faster-whisper`、`sounddevice` 以及录音设备；大模型文件可以通过 `ASR_MODEL_DIR` 指向 F 盘。

我把发布版的用户资料设成空白示例。第一次运行会在本机建立记忆库。开发和验收过程见 [开发报告](../开发报告.md)。


## 测试环境

先在虚拟环境所在目录执行 `.\.venv\Scripts\Activate.ps1`，然后执行 `python -m pip install -r requirements-dev.txt`。在仓库根目录执行 `python run_checks.py`。

默认端口 8001。首次使用可先打开仓库中的动作预览页。空密钥会阻止模型服务启动。为不同使用者启动独立进程，并在启动前设置 `BAIXING_MEMORY_DB` 指向各自的数据库文件。

## 可选的素材重建

运行现有界面无需原始素材。需要手动重新生成时，三个 gen_ 脚本从仓库下的 source-assets 读取背景图、人物图、baixing_live2d 子目录。也可设置 DIALOG_ASSETS 指向已有的素材根目录。原始素材目录已加入忽略列表。
