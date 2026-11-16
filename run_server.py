"""Windowless supervisor for the 小场面 local server.

Launched by 启动小场面.bat via the packaged server or pythonw.exe (no console window). If the server
crashes it restarts automatically; all logs go to data/logs/server.log.
"""
from __future__ import annotations

import logging
import os
import socket
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

DATA_DIR = Path(os.environ.get("MIRROR_DATA_DIR", ROOT / "data"))
LOG_DIR = DATA_DIR / "logs"
LOG_DIR.mkdir(parents=True, exist_ok=True)

logger = logging.getLogger("youpu.supervisor")
logger.setLevel(logging.INFO)
_handler = RotatingFileHandler(LOG_DIR / "server.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8")
_handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
_root = logging.getLogger()
_root.setLevel(logging.INFO)
_root.addHandler(_handler)
# NOTE: no handler on the child logger — it propagates to root exactly once.


def port_in_use(host: str, port: int) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.4)
        return sock.connect_ex((host, port)) == 0


def main() -> None:
    host = os.environ.get("MIRROR_HOST", "127.0.0.1")
    port = int(os.environ.get("MIRROR_PORT", "8765"))
    if port_in_use(host, port):
        logger.info("server already running on %s:%s; supervisor exits", host, port)
        return

    import uvicorn

    logger.info("supervisor starting uvicorn on %s:%s", host, port)
    while True:
        try:
            uvicorn.run(
                "app.server:app",
                host=host,
                port=port,
                log_config=None,
                access_log=False,
                # The ASR/interview sockets are application-heartbeated. Do
                # not let uvicorn's protocol ping timeout close a healthy long
                # interview (observed at ~60s in the field).
                ws_ping_interval=None,
                ws_ping_timeout=None,
            )
            logger.warning("uvicorn exited normally; restarting in 2s")
        except Exception:  # noqa: BLE001
            logger.exception("uvicorn crashed; restarting in 2s")
        time.sleep(2)


if __name__ == "__main__":
    main()
