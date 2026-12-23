# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the 小场面 desktop server.

Build from the project root:
    pyinstaller packaging/xiaochangmian-server.spec
"""
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

ROOT = Path(SPECPATH).parent
WEB = ROOT / "web"

datas = [(str(WEB), "web"), (str(ROOT / "VERSION"), ".")]
hiddenimports = (
    ["app.server"]
    + collect_submodules("uvicorn")
    + collect_submodules("websockets")
    + collect_submodules("fastapi")
    + collect_submodules("starlette")
    + collect_submodules("pydantic")
    + collect_submodules("edge_tts")
)

a = Analysis(
    [str(ROOT / "run_server.py")],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "faster_whisper", "ctranslate2", "onnxruntime", "torch",
        "scipy", "pandas", "pyarrow", "numba", "llvmlite",
        "hf_xet", "soundfile", "tokenizers", "huggingface_hub",
    ],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="小场面-server",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="小场面-server",
)
