"""白星 —— 启动入口（原生窗口）

    cd D:\\kkkk\\PythonProject\\companion
    $env:PYTHONUTF8=1; $env:PYTHONIOENCODING='utf-8'; D:\\conda-envs\\langchain1.2\\python.exe -u run.py

**默认开的是桌宠窗口**（360×560、无边框、置顶、可拖）—— 页面是 `static/pet.html`。
想开原来那个 1080×740 的大窗（历史 / 氛围条 / 图鉴页都在那儿）：

    ... -u run.py --full

⚠️ **那两个环境变量前缀别省** —— 少了它们，只要输出被重定向（管道 / 写文件），
   光 `print("🌙 …")` 这行就会 `UnicodeEncodeError` 把启动打死。
   （上面是 PowerShell 写法；cmd 用 `set PYTHONUTF8=1&& set PYTHONIOENCODING=utf-8&& …`）

想在浏览器里开（不开窗口；`--full` 可叠加）：

    ... -u run.py --browser
    ... -u run.py --full --browser

命令行版仍然是 `python -u chat.py`。

外壳用 **pywebview**：后台线程起 uvicorn，主线程开一个**原生窗口**
（Windows 上走系统自带的 WebView2 —— 没有地址栏、没有标签页）。
没装 pywebview 会自动退回浏览器模式，不会起不来。

⚠️ 不要改成 `uvicorn --reload`：reload 会让模型和数据库连接被反复重建，得不偿失。
"""

from __future__ import annotations

import socket
import sys
import threading
import time
import webbrowser

import uvicorn

import config

_URL: str = f"http://{config.SERVER_HOST}:{config.SERVER_PORT}/"

# 桌宠窗口的尺寸 —— 和 static/pet.html 的布局是一套的，改一边就得改另一边
_PET_SIZE: tuple[int, int] = (360, 560)
_FULL_SIZE: tuple[int, int] = (1080, 740)


class PetApi:
    """桌宠窗口要的两个动作（前端通过 `window.pywebview.api` 调）。

    ★ 为什么不用 pywebview 的 `easy_drag`：它让**整个页面**都能拖，
      输入框里选字、按钮点击都会被抢走。这里只让页头（#bar）拖。
    """

    def move_by(self, dx: float, dy: float) -> None:
        """按增量挪窗口 —— JS 传的是两次 pointermove 的屏幕坐标差。"""
        import webview

        win = webview.windows[0]
        win.move(int(win.x + dx), int(win.y + dy))

    def quit(self) -> None:
        import webview

        webview.windows[0].destroy()


def _serve() -> None:
    """在后台线程里跑 uvicorn。

    uvicorn 只在主线程装信号处理（它自己判断），所以在子线程里跑是安全的。
    `log_level="warning"` —— 别把访问日志刷进窗口旁边。
    """
    uvicorn.run(
        "server:app",
        host=config.SERVER_HOST,
        port=config.SERVER_PORT,
        reload=False,
        workers=1,
        log_level="warning",
    )


def _wait_until_up(timeout: float = 15.0) -> bool:
    """等端口能连上 —— 比 sleep 一个魔数可靠。"""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as sock:
            sock.settimeout(0.3)
            if sock.connect_ex((config.SERVER_HOST, config.SERVER_PORT)) == 0:
                return True
        time.sleep(0.15)
    return False


def _block_forever() -> None:
    """浏览器模式：主线程挂住，别让它退出把后台服务带走。"""
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\n🌙 已退出。")


def main() -> None:
    full = "--pet" not in sys.argv or "--full" in sys.argv
    target = _URL if full else _URL + "static/pet.html"

    threading.Thread(target=_serve, daemon=True).start()
    if not _wait_until_up():
        print("⚠️ 服务没起来（端口被占？）—— 下面应该有报错。")
    print(f"🌙 白星 —— {target}")

    if "--browser" in sys.argv:
        webbrowser.open(target)
        _block_forever()
        return

    try:
        import webview
    except ImportError:
        print("（没装 pywebview —— 退回浏览器模式。想开原生窗口：pip install pywebview）")
        webbrowser.open(target)
        _block_forever()
        return

    if full:
        webview.create_window("白星", target, width=1080, height=740, min_size=(860, 560))
    else:
        webview.create_window(
            "白星",
            target,
            width=_PET_SIZE[0],
            height=_PET_SIZE[1],
            frameless=True,      # 无边框：页头和圆角都是页面自己画的
            on_top=True,         # 常驻桌面
            resizable=False,
            transparent=True,    # 圆角要它。⚠️ 若 Windows 上看到白角/黑角：
                                 #    改 False，并去掉 pet.html 里 .pet 的 border-radius
            js_api=PetApi(),
        )
    webview.start()  # 阻塞到窗口关闭；后台服务是守护线程，会跟着退出


if __name__ == "__main__":
    main()
