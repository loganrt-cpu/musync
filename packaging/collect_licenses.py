r"""Rebuilds the licenses folder from the libraries' own sources.

Run it after adding a library, or when Qt or pygame get a big update:

    .venv\Scripts\python.exe packaging\collect_licenses.py

add_licenses.py, a part of every build, stops it if the app has a file in it
that no text here covers.
"""

from __future__ import annotations

import json
import posixpath
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from functools import cache
from importlib.metadata import distribution, version
from pathlib import Path

from add_licenses import sdl_versions

OUT = Path(__file__).resolve().parent.parent / "licenses"
RULE = "=" * 78
# Parts of Qt that aren't in what we ship: other systems, tests and build tools.
QT_MODULES = {"qtcore", "qtgui", "qtnetwork", "qtsvg", "qtimageformats"}
QT_SKIP = re.compile(r"^(cmake|tests)/|/(android|cocoa|forkfd|gradle|kernel|pixman|wasm|xcb)/")

libraries: list[tuple[str, str, str, str]] = []


@cache
def web(address: str) -> str:
    try:
        with urllib.request.urlopen(address, timeout=20) as response:
            raw = response.read()
    except OSError as error:
        raise SystemExit(f"{address}: {error}") from None
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return raw.decode("cp1252")


def github(repo: str, ref: str, path: str) -> str:
    return f"https://raw.githubusercontent.com/{repo}/{ref}/{path}"


def fetch(addresses: list[str]) -> list[str]:
    with ThreadPoolExecutor(12) as pool:
        return list(pool.map(web, addresses))


def own(package: str, *names: str) -> str:
    """License files that an installed package brings along."""
    files = {f.name: f for f in distribution(package).files if ".dist-info" in str(f)}
    return "\n\n".join(files[name].read_text(encoding="utf-8") for name in names)


def tidy(text: str) -> str:
    lines = [line.rstrip() for line in text.replace("\f", "\n").splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip("\n")


def write(
    name: str, use: str, holder: str, license: str, site: str, files: str,
    *texts: str | tuple[str, str],
) -> None:  # fmt: skip
    """`files` says what in the app this covers. `texts` may have a heading each."""
    parts = [
        f"{name}\n\nCopyright (c) {holder}\n\n"
        f"License: {license}\nWebsite: {site}\nFiles:   {files}"
    ]
    for text in texts:
        heading, body = text if isinstance(text, tuple) else ("", text)
        parts.append(f"{RULE}\n{heading}\n{RULE}" if heading else RULE)
        parts.append(tidy(body))
    (OUT / f"{name}.txt").write_text("\n\n".join(parts) + "\n", encoding="utf-8", newline="\n")
    libraries.append((name, use, holder, license))


def qt_parts(qt: str) -> list[tuple[str, str]]:
    """Other people's code inside Qt, from the lists Qt keeps of it."""
    lists = []
    for repo in ("qtbase", "qtimageformats"):
        tree = web(f"https://api.github.com/repos/qt/{repo}/git/trees/v{qt}?recursive=1")
        paths = [entry["path"] for entry in json.loads(tree)["tree"]]
        lists += [
            (f"qt/{repo}", path)
            for path in paths
            if path.endswith("/qt_attribution.json") and not QT_SKIP.search(path)
        ]
    parts = []
    for (repo, path), raw in zip(lists, fetch([github(r, f"v{qt}", p) for r, p in lists])):
        found = json.loads(raw, strict=False)
        for part in found if isinstance(found, list) else [found]:
            if part.get("QDocModule") not in QT_MODULES:
                continue
            here = posixpath.dirname(path)
            names = part.get("LicenseFiles") or [part.get("LicenseFile")]
            paths = [posixpath.normpath(f"{here}/{name}") for name in names if name] or [
                f"LICENSES/{name}.txt" for name in re.split(r" AND | OR ", part["LicenseId"])
            ]
            if name := part.get("CopyrightFile"):
                file = posixpath.normpath(f"{here}/{name}")
                part["Copyright"] = web(github(repo, f"v{qt}", file))
            parts.append((part, [github(repo, f"v{qt}", p) for p in paths]))
    fetch([address for _, addresses in parts for address in addresses])

    about, texts = [], {}
    for part, addresses in sorted(parts, key=lambda p: p[0]["Name"].lower()):
        rights = part.get("Copyright") or ""
        lines = [part["Name"], f"License: {part['License']}", part.get("Homepage") or ""]
        lines += rights if isinstance(rights, list) else rights.splitlines()
        about.append("\n    ".join(line.strip() for line in lines if line.strip()))
        for address in addresses:  # many share one text
            text = tidy(web(address))
            texts.setdefault(re.sub(r"\s+", " ", text), (text, []))[1].append(part["Name"])
    return [("Parts of Qt made by others", "\n\n".join(about))] + [
        ("For " + ", ".join(dict.fromkeys(names)), text) for text, names in texts.values()
    ]


def pygame_parts(pygame: str) -> list[tuple[str, str]]:
    def theirs(name: str) -> str:
        return github("pygame-community/pygame-ce", pygame, f"docs/licenses/LICENSE.{name}.txt")

    def sdl(name: str, path: str) -> str:
        return github(f"libsdl-org/{name}", f"release-{sdl_versions()[name]}", path)

    extra = "VisualC/external/{}/x64/LICENSE.{}.txt"
    places = {
        "SDL": sdl("SDL", "LICENSE.txt"),
        "HIDAPI, in SDL": sdl("SDL", "src/hidapi/LICENSE-bsd.txt"),
        "yuv2rgb, in SDL": sdl("SDL", "src/video/yuv2rgb/LICENSE"),
        "FreeBSD's math library, in SDL": sdl("SDL", "src/libm/k_cos.c"),
        "SDL_image": sdl("SDL_image", "LICENSE.txt"),
        "NanoSVG, in SDL_image": sdl("SDL_image", "src/nanosvg.h"),
        "QOI, in SDL_image": sdl("SDL_image", "src/qoi.h"),
        "SDL_mixer": sdl("SDL_mixer", "LICENSE.txt"),
        "dr_libs, in SDL_mixer": sdl("SDL_mixer", "src/codecs/dr_libs/LICENSE"),
        "minimp3, in SDL_mixer": sdl("SDL_mixer", "src/codecs/minimp3/LICENSE"),
        "TiMidity, in SDL_mixer": sdl("SDL_mixer", "src/codecs/timidity/COPYING"),
        "SDL_ttf": sdl("SDL_ttf", "LICENSE.txt"),
        "HarfBuzz, in SDL_ttf": sdl("SDL_ttf", extra.format("lib", "harfbuzz")),
        "FreeType": theirs("freetype"),
        "libjpeg": theirs("jpeg"),
        "libogg": theirs("ogg-vorbis"),
        "libpng": theirs("png"),
        "libtiff": theirs("tiff"),
        "libwebp": theirs("webp"),
        "libxmp": sdl("SDL_mixer", extra.format("optional", "xmp")),
        "Opus": theirs("opus"),
        "opusfile": theirs("opusfile"),
        "PortMidi": theirs("portmidi"),
        "WavPack": sdl("SDL_mixer", extra.format("optional", "wavpack")),
        "zlib": theirs("zlib"),
    }
    texts = dict(zip(places, fetch(list(places.values()))))
    for name in texts:
        if places[name].endswith((".h", ".c")):  # the license is in the first comments
            comments = re.findall(r"/\*(.*?)\*/", texts[name], re.S)
            text = next(c for c in comments if "opyright" in c).split("\n-- About")[0]
            texts[name] = re.sub(r"^ \* ?", "", text, flags=re.M)
    texts["FreeSansBold font"] = (
        "Copyright 2002 Free Software Foundation.\n"
        "GNU General Public License (see LICENSE.txt). https://www.gnu.org/software/freefont/"
    )
    return list(texts.items())


def rust_parts() -> str:
    """What cryptography's compiled half is made of."""
    files = distribution("cryptography").files
    sbom = next(f for f in files if f.name == "cryptography-rust.cyclonedx.json")
    parts = json.loads(sbom.read_text(encoding="utf-8"))["components"]
    lines = [
        f"{p['name']} {p['version']}: {p['licenses'][0]['expression']}"
        for p in parts
        if not p["name"].startswith("cryptography")
    ]
    return "Where there's a choice, they're used under Apache 2.0.\n\n" + "\n".join(lines)


def main() -> None:
    OUT.mkdir(exist_ok=True)
    qt, pygame = version("PyQt6-Qt6"), version("pygame-ce")
    python = "v" + ".".join(map(str, sys.version_info[:3]))
    crates = {
        "asn1": github("alex/rust-asn1", "main", "LICENSE"),
        "openssl-sys": github("sfackler/rust-openssl", "master", "openssl-sys/LICENSE-MIT"),
        "pem": github("jcreekmore/pem-rs", "master", "LICENSE.md"),
    }
    write(
        "PyQt6",
        "Connects Python to Qt.",
        "Riverbank Computing Limited <info@riverbankcomputing.com>",
        "GNU General Public License, version 3",
        "https://www.riverbankcomputing.com/software/pyqt/",
        "PyQt6, PyQt6/Qt*.pyd, PyQt6/sip*.pyd",
        "The text of its license is in LICENSE.txt, as Musync has the same one.",
        ("The sip module", own("PyQt6-sip", "LICENSE")),
    )
    write(
        "Qt",
        "Draws the app and the overlay, and downloads covers.",
        "The Qt Company Ltd. and other contributors",
        "GNU Lesser General Public License, version 3",
        "https://www.qt.io/",
        "PyQt6/Qt6/**",
        own("PyQt6-Qt6", "LICENSE"),
        (
            "The GNU General Public License",
            "Its version 3, which the above adds to, is in LICENSE.txt.",
        ),
        *qt_parts(qt),
    )
    write(
        "pygame-ce",
        "Reads controllers, with SDL.",
        "Pete Shinners and other contributors; SDL (c) Sam Lantinga",
        "GNU Lesser General Public License, version 2.1; SDL: zlib License",
        "https://pyga.me/",
        "pygame, pygame/**, SDL2*.dll, freetype.dll, libjpeg-*.dll, libogg-*.dll, libopus-*.dll, "
        "libopusfile-*.dll, libpng*.dll, libtiff-*.dll, libwavpack-*.dll, libwebp-*.dll, "
        "libwebpdemux-*.dll, libxmp.dll, portmidi.dll",
        web(github("pygame-community/pygame-ce", pygame, "docs/LGPL.txt")),
        *pygame_parts(pygame),
    )
    write(
        "Python",
        "Runs Musync, which is written in it.",
        "Python Software Foundation",
        "Python Software Foundation License, version 2",
        "https://www.python.org/",
        "python3*.dll, base_library.zip, libcrypto-*.dll, libssl-*.dll, libffi-*.dll, "
        "typing_extensions, VCRUNTIME140*.dll, ucrtbase.dll, api-ms-win-*.dll",
        Path(sys.base_prefix, "LICENSE.txt").read_text(encoding="utf-8"),
        (
            "Parts of Python made by others",
            web(github("python/cpython", python, "Doc/license.rst"))
            .split("Licenses and Acknowledgements for Incorporated Software\n")[1]
            .lstrip("="),
        ),
        ("XZ Utils", web(github("tukaani-project/xz", "master", "COPYING.0BSD"))),
        (
            "Microsoft Visual C++ Runtime",
            "Copyright (c) Microsoft Corporation. All rights reserved.\n"
            "Python and Qt need these files, and Microsoft lets programs bring them along.",
        ),
    )
    write(
        "cryptography",
        "Encrypts party messages.",
        "Individual contributors; OpenSSL (c) The OpenSSL Project Authors",
        "Apache License 2.0, or BSD 3-clause",
        "https://cryptography.io/",
        "cryptography, cryptography/**, cryptography-*.dist-info/**, _cffi_backend*.pyd",
        own("cryptography", "LICENSE", "LICENSE.BSD", "LICENSE.APACHE"),
        ("OpenSSL", "Copyright (c) The OpenSSL Project Authors. Apache License 2.0, above."),
        ("cffi", own("cffi", "LICENSE")),
        ("Parts written in Rust", rust_parts()),
        *zip(crates, fetch(list(crates.values()))),
    )
    write(
        "paho-mqtt",
        "Carries party messages.",
        "Eclipse Foundation, Inc. and its licensors",
        "Eclipse Distribution License 1.0 (BSD 3-clause)",
        "https://eclipse.dev/paho/",
        "paho",
        own("paho-mqtt", "edl-v10"),
    )
    write(
        "websockets",
        "Talks to the browser extension.",
        "Aymeric Augustin and contributors",
        "BSD 3-clause",
        "https://websockets.readthedocs.io/",
        "websockets, websockets/**, websockets-*.dist-info/**",
        own("websockets", "LICENSE"),
    )
    write(
        "PyWinRT",
        "Reads and controls what's playing in Windows.",
        "Microsoft Corporation, David Lechner",
        "MIT",
        "https://github.com/pywinrt/pywinrt",
        "winrt, winrt/**",
        own("winrt-runtime", "LICENSE"),
    )
    write(
        "PyInstaller",
        "Packs Musync into a program.",
        "PyInstaller Development Team, Giovanni Bajo, McMillan Enterprises, Inc.",
        "GNU General Public License, version 2 or later, with an exception for packed programs",
        "https://pyinstaller.org/",
        "Musync.exe, _pyi_rth_utils",
        own("pyinstaller", "COPYING.txt"),
    )
    write(
        "Inno Setup",
        "Installs and removes Musync.",
        "Jordan Russell; portions (c) Martijn Laan",
        "Inno Setup License",
        "https://jrsoftware.org/isinfo.php",
        "unins000.exe, unins000.dat",
        web(github("jrsoftware/issrc", "main", "license.txt")),
    )
    entries = "\n".join(
        f"- **[{name}]({name.replace(' ', '%20')}.txt)**: {use}\n"
        f"  \u00a9 {holder.split(' <')[0].replace('(c)', chr(0xA9))}. {license}."
        for name, use, holder, license in libraries
    ).replace("..", ".")
    (OUT / "README.md").write_text(
        "# Libraries\n\nMusync is built with these. Click one for its full license.\n\n"
        f"{entries}\n",
        encoding="utf-8",
        newline="\n",
    )
    for file in sorted(OUT.iterdir()):
        print(f"{file.stat().st_size:>8}  {file.name}")


if __name__ == "__main__":
    main()
