"""Puts the licenses and the privacy policy into a freshly built app.

build.ps1 runs it. It stops the build if the app has something in it that no
text in the licenses folder covers: then collect_licenses.py needs an entry for
that. It also lists the versions used and where their source code is, for the
app and for its page on GitHub.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from functools import cache
from importlib.metadata import version
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
REPOSITORY = os.environ.get("GITHUB_REPOSITORY") or "loganrt-cpu/musync"
PACKAGES = (
    "PyQt6", "PyQt6-sip", "pygame-ce", "cryptography", "cffi", "paho-mqtt", "websockets",
    "winrt-runtime", "typing-extensions", "pyinstaller",
)  # fmt: skip


@cache
def sdl_versions() -> dict[str, str]:
    os.environ["PYGAME_HIDE_SUPPORT_PROMPT"] = "1"
    import pygame
    from pygame import font, image, mixer

    found = {
        "SDL": pygame.get_sdl_version(),
        "SDL_image": image.get_sdl_image_version(),
        "SDL_mixer": mixer.get_sdl_mixer_version(),
        "SDL_ttf": font.get_sdl_ttf_version(),
    }
    return {name: ".".join(map(str, numbers)) for name, numbers in found.items()}


def covered() -> list[str]:
    """Files and Python packages that the license texts say they're for."""
    patterns = []
    for text in (ROOT / "licenses").glob("*.txt"):
        files = re.search(r"^Files: +(.+)$", text.read_text(encoding="utf-8"), re.M)
        patterns += files[1].split(", ")
    return patterns


def contents(app: Path) -> set[str]:
    """The files that came with libraries, and the Python packages inside Musync.exe."""
    from PyInstaller.archive.readers import CArchiveReader

    folder = app / "_internal"  # what's next to it is our own
    files = {f.relative_to(folder).as_posix() for f in folder.rglob("*") if f.is_file()}
    program = CArchiveReader(str(app / "Musync.exe"))
    archive = next(name for name in program.toc if name.endswith(".pyz"))
    packages = {name.split(".")[0] for name in program.open_embedded_archive(archive).toc}
    return files | packages


def uncovered(names: set[str], patterns: list[str]) -> list[str]:
    ours = {"musync"} | sys.stdlib_module_names  # Python's own modules come with its license
    return sorted(
        name
        for name in names
        if name.removesuffix(".pyd") not in ours
        and not any(PurePosixPath(name).full_match(pattern) for pattern in patterns)
    )


def sources(app_version: str) -> str:
    """Which versions are in this build, and where to get their source code."""
    qt = version("PyQt6-Qt6")
    python = ".".join(map(str, sys.version_info[:3]))
    found = {
        f"Musync {app_version}": f"https://github.com/{REPOSITORY}/tree/v{app_version}",
        f"Qt {qt}": f"https://download.qt.io/archive/qt/{qt.rpartition('.')[0]}/{qt}/single/",
        f"Python {python}": f"https://www.python.org/ftp/python/{python}/",
    }
    for name in PACKAGES:
        number = version(name)
        found[f"{name} {number}"] = f"https://pypi.org/project/{name}/{number}/#files"
    for name, number in sdl_versions().items():
        found[f"{name} {number}"] = (
            f"https://github.com/libsdl-org/{name}/releases/tag/release-{number}"
        )
    return "\n".join(f"- {name}: <{address}>" for name, address in found.items())


def plain(markdown: str) -> str:
    """For the installer, which shows text as it is."""
    text = re.sub(r"\[([^\]]+)\]\((http[^)]+)\)", r"\1 (\2)", markdown)
    text = re.sub(r"^#+ |\*\*|`", "", text, flags=re.M)
    # One line per paragraph, so it fits any width
    return re.sub(r"(?<=\S)\n(?=[^\n-])", " ", re.sub(r"\n +", "\n", text))


def main(folder: str) -> None:
    app, build = Path(folder), ROOT / "build"
    if missing := uncovered(contents(app), covered()):
        raise SystemExit("No license text covers: " + ", ".join(missing))
    version_file = (ROOT / "musync/__init__.py").read_text(encoding="utf-8")
    app_version = re.search(r'__version__ = "(.+?)"', version_file)[1]
    versions = sources(app_version)

    for name in ("LICENSE.txt", "PRIVACY.md"):
        shutil.copy(ROOT / name, app / name)
    shutil.copytree(ROOT / "licenses", app / "licenses", dirs_exist_ok=True)
    with open(app / "licenses/README.md", "a", encoding="utf-8", newline="\n") as file:
        file.write(f"\n## Versions and source code\n\n{versions}\n")

    page = f"https://github.com/{REPOSITORY}/blob/v{app_version}"
    (build / "release_notes.md").write_text(
        f"[License]({page}/LICENSE.txt) (GNU GPL, version 3) \u00b7 "
        f"[Library licenses]({page}/licenses/README.md) \u00b7 "
        f"[Privacy policy]({page}/PRIVACY.md)\n\n"
        f"<details><summary>Versions and source code</summary>\n\n{versions}\n\n</details>\n",
        encoding="utf-8",
        newline="\n",
    )
    (build / "before_install.txt").write_text(
        "Musync is free software under the GNU General Public License, version 3, and comes "
        "with no warranty. After installing, the license is in Musync under About.\n\n"
        + plain((ROOT / "PRIVACY.md").read_text(encoding="utf-8")),
        encoding="utf-8-sig",  # how Inno Setup knows it's UTF-8
    )
    print(f"{len(list((app / 'licenses').glob('*.txt')))} license texts cover everything")


if __name__ == "__main__":
    main(sys.argv[1])
