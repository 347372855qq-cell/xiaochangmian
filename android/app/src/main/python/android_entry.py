"""Chaquopy entry: start existing FastAPI app on loopback for WebView."""
from __future__ import annotations
import os


def start_server(data_dir: str) -> None:
    os.environ["MIRROR_DATA_DIR"] = data_dir
    os.environ.setdefault("MIRROR_ASR", "auto")
    import uvicorn
    uvicorn.run(
        "app.server:app",
        host="127.0.0.1",
        port=8765,
        log_level="info",
        access_log=False,
        ws_ping_interval=None,
        ws_ping_timeout=None,
    )
