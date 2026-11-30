from pathlib import Path
import ctypes
import logging
import os
import socket
import sys
import threading
import time

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
sys.path.insert(0, str(PROJECT))
sys.dont_write_bytecode = True


def main() -> None:
    import uvicorn
    import webview
    from fastapi.responses import FileResponse
    from server import app

    art = HERE / "art"
    images = {
        "/static/" + image.relative_to(art).as_posix(): image
        for image in art.glob("*/*.webp")
    }

    # 新页面和原项目 API 使用同一地址，沿用原有的立绘、语音及记忆。
    @app.middleware("http")
    async def desktop_page(request, call_next):
        if request.method == "GET" and request.url.path == "/":
            return FileResponse(HERE / "index.html")
        if request.method in {"GET", "HEAD"} and request.url.path in images:
            return FileResponse(images[request.url.path], media_type="image/webp")
        return await call_next(request)

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        address = f"http://127.0.0.1:{listener.getsockname()[1]}"
        server = uvicorn.Server(uvicorn.Config(app, log_config=None, access_log=False))
        worker = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
        worker.start()
        try:
            deadline = time.monotonic() + 45
            while not server.started:
                if not worker.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("白星服务启动失败，请查看启动日志。")
                time.sleep(0.1)
            webview.create_window("白星", address, width=1080, height=740, min_size=(860, 560))
            webview.start(gui="edgechromium")
        finally:
            server.should_exit = True
            worker.join(timeout=5)


if __name__ == "__main__":
    try:
        # pythonw 启动时没有终端，诊断信息写入本机日志。
        log_dir = Path(os.environ["LOCALAPPDATA"]) / "Baixing"
        log_dir.mkdir(exist_ok=True)
        with (log_dir / "startup.log").open("w", encoding="utf-8", buffering=1) as log:
            sys.stdout = sys.stderr = log
            logging.basicConfig(stream=log, level=logging.WARNING)
            try:
                main()
            except Exception:
                logging.exception("白星启动异常")
                raise
    except Exception as exc:
        ctypes.windll.user32.MessageBoxW(0, f"{exc}\n日志位置：%LOCALAPPDATA%\\Baixing\\startup.log", "白星", 16)
