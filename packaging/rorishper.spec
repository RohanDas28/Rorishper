# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller specification for packaging Rorishper on Windows."""

from pathlib import Path
import sysconfig

from PyInstaller.utils.hooks import collect_data_files

block_cipher = None
ROOT = Path(SPECPATH).resolve().parent

datas = [
    (str(ROOT / "icons"), "icons"),
    (str(ROOT / "rorishper" / "ui" / "styles" / "styles.qss"), "rorishper/ui/styles"),
    (str(ROOT / "version.json"), "."),
    (str(ROOT / "settings.json"), "."),
    (str(ROOT / "requirements.txt"), "."),
] + collect_data_files("faster_whisper", includes=["assets/*"])

binaries = []
nvidia_root = Path(sysconfig.get_paths()["purelib"]) / "nvidia"
if nvidia_root.is_dir():
    for bin_dir in nvidia_root.rglob("bin"):
        if bin_dir.is_dir():
            for dll in bin_dir.glob("*.dll"):
                binaries.append((str(dll), "."))

hiddenimports = [
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "PySide6.QtSvg",
    "faster_whisper",
    "ctranslate2",
    "sounddevice",
    "pyperclip",
    "numpy",
    "pynvml",
    "onnxruntime",
]

a = Analysis(
    [str(ROOT / "app.py")],
    pathex=[str(ROOT)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "customtkinter", "pystray", "PIL", "PySide6.QtWebEngine", "PySide6.QtWebEngineWidgets"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

# Deduplicate NVIDIA DLLs that PyInstaller hooks also pull into nvidia/*/bin/,
# keeping the top-level _internal/*.dll copy so CTranslate2/ONNX always find them.
_seen_top_dlls = {
    entry[0].lower()
    for entry in a.binaries
    if "\\" not in entry[0] and "/" not in entry[0] and entry[0].lower().endswith(".dll")
}
_deduped_binaries = [
    entry
    for entry in a.binaries
    if not (
        entry[0].replace("\\", "/").lower().startswith("nvidia/")
        and Path(entry[0]).name.lower() in _seen_top_dlls
    )
]
a.binaries = type(a.binaries)(_deduped_binaries)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="Rorishper",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ROOT / "icons" / "app.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name="Rorishper",
)
