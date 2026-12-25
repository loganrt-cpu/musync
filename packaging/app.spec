# PyInstaller recipe. Run it through build.ps1, not directly.
import re
from pathlib import Path

from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules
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
    binaries=collect_dynamic_libs("winrt"),
    # Loaded by name at run time, so PyInstaller can't see them.
    hiddenimports=collect_submodules("winrt") + collect_submodules("pygame._sdl2"),
    excludes=["tkinter", "numpy", "pytest", "PyQt6.QtPdf", "PyQt6.QtQml", "PyQt6.QtQuick"],
)

# Parts of Qt this app never uses.
UNUSED = ("opengl32sw.dll", "qt6pdf.dll", "qpdf.dll", "qt6/translations")
def used(entry):
    return not any(part in entry[0].replace("\\", "/").lower() for part in UNUSED)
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
