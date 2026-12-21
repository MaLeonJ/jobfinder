#!/usr/bin/env python3
"""Punto de entrada de JobFinder: levanta FastAPI en local y abre la ventana de escritorio."""

from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import time

import requests
import uvicorn

from app.main import create_app
from app.seed import load_demo_jobs


def _find_free_port(host: str = "127.0.0.1") -> int:
    # Pido un puerto libre al sistema para no chocar con otros servidores locales
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind((host, 0))
        return int(s.getsockname()[1])


def _wait_for_server(url: str, timeout: float = 10.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            r = requests.get(f"{url}/api/health", timeout=0.5)
            if r.status_code == 200:
                return True
        except Exception:
            pass
        time.sleep(0.04)
    return False


def main() -> None:
    parser = argparse.ArgumentParser(description="JobFinder — Buscador local de vacantes y tracker")
    parser.add_argument("--web", action="store_true", help="Levanta solo el servidor local sin ventana de escritorio")
    parser.add_argument("--port", type=int, default=0, help="Puerto local (0 busca uno libre automáticamente)")
    parser.add_argument("--demo", action="store_true", help="Precarga vacantes de ejemplo para probar la interfaz")
    args = parser.parse_args()

    host = "127.0.0.1"
    port = args.port or _find_free_port(host)
    url = f"http://{host}:{port}"

    fastapi_app = create_app()
    if args.demo:
        load_demo_jobs(fastapi_app.state.db)

    if args.web:
        print(f"JobFinder corriendo en {url}")
        uvicorn.run(fastapi_app, host=host, port=port, log_level="warning")
        return

    # El servidor corre en segundo plano mientras pywebview mantiene la ventana abierta
    config = uvicorn.Config(fastapi_app, host=host, port=port, log_level="warning", access_log=False)
    server = uvicorn.Server(config)
    server_thread = threading.Thread(target=server.run, daemon=True)
    server_thread.start()

    if not _wait_for_server(url):
        print("Error: el servidor interno de JobFinder no arrancó a tiempo.", file=sys.stderr)
        sys.exit(1)

    # En Linux/Wayland uso PyQt6-WebEngine; en Windows/macOS pywebview usa el motor nativo del sistema
    if sys.platform.startswith("linux"):
        os.environ.setdefault("QT_API", "pyqt6")
        os.environ.setdefault("QT_QPA_PLATFORM", "wayland;xcb")
        os.environ.setdefault("QTWEBENGINE_CHROMIUM_FLAGS", "--disable-gpu-sandbox")

    import webview  # type: ignore

    webview.create_window(
        title="JobFinder",
        url=url,
        width=1220,
        height=780,
        min_size=(880, 580),
        background_color="#1B1D21",
        text_select=True,
    )
    if sys.platform.startswith("linux"):
        webview.start(gui="qt")
    else:
        webview.start()
    server.should_exit = True


if __name__ == "__main__":
    main()
