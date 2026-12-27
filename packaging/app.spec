# PyInstaller recipe. Run it through build.ps1, not directly.
import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules, get_package_paths
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo,
)

ROOT = Path(SPECPATH).parent
NAME = "Musync"
VERSION = re.search(r'__version__ = "(.+?)"', (ROOT / "musync/__init__.py").read_text())[1]
numbers = tuple(int(n) for n in VERSION.split(".")) + (0,)

version_info = VSVersionInfo(
    ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
    kids=[
        StringFileInfo([StringTable("040904B0", [
            StringStruct("FileDescription", NAME),
            StringStruct("ProductName", NAME),
            StringStruct("LegalCopyright", "Copyright (C) 2026 loganrt-cpu. GNU GPL, version 3."),
            StringStruct("FileVersion", VERSION),
            StringStruct("ProductVersion", VERSION),
            StringStruct("OriginalFilename", f"{NAME}.exe"),
        ])]),
        VarFileInfo([VarStruct("Translation", [1033, 1200])]),
    ],
)

analysis = Analysis(
    [str(ROOT / "packaging/launcher.py")],
    pathex=[str(ROOT)],
    binaries=collect_dynamic_libs("winrt")
    + [(str(Path(get_package_paths("pygame")[1], "SDL2.dll")), ".")],  # see sdl.py
    # Loaded by name at run time, so PyInstaller can't see them.
    hiddenimports=collect_submodules("winrt"),
    excludes=[
        "tkinter", "numpy", "pytest", "pygame",
        # Optional, and Smart App Control blocks it. The Python version does the same.
        "websockets.speedups",
    ],
)

UNUSED = (
    # Parts of Qt this app never uses.
    "opengl32sw.dll", "qt6pdf.dll", "qpdf.dll", "pyside6/translations",
    # For encryption, Qt would take these from any other program on the PC that has
    # them, and PyInstaller too. Without them, it uses what Windows has.
    "qopensslbackend.dll", "libcrypto-3-x64.dll", "libssl-3-x64.dll",
)
def used(entry):
    name = entry[0].replace("\\", "/").lower()
    return not any(part in name for part in UNUSED)
analysis.binaries = [e for e in analysis.binaries if used(e)]
analysis.datas = [e for e in analysis.datas if used(e)]

exe = EXE(
    PYZ(analysis.pure),
    analysis.scripts,
    exclude_binaries=True,
    name=NAME,
    icon=str(ROOT / "build/app.ico"),
    version=version_info,
    console=False,
    upx=False,  # compressed programs get flagged by antivirus more often
)
COLLECT(exe, analysis.binaries, analysis.datas, name=NAME, upx=False)
