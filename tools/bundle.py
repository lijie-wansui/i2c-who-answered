"""Create portable ZIPs and a static demo using only the supplied public assets."""
from __future__ import annotations

import argparse
from base64 import b64encode
from hashlib import sha256
import os
from pathlib import Path
import shutil
import sys
from zipfile import ZipFile, ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from install import SOURCE, files
from demo import build
from who import new_folder, utf8_console

NAME = "i2c-who-answered"


def pack(target: Path, entries: dict):
    with ZipFile(target, "x", compression=ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(entries):
            info = ZipInfo(name)
            info.external_attr = 0o100644 << 16
            archive.writestr(info, entries[name], compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(target) as archive:
        if archive.testzip() or set(archive.namelist()) != set(entries):
            raise ValueError(f"Zip verification failed: {target.name}")


def decorate_site(site: Path):
    """Keep the stand-alone reports intact. Add only site-specific navigation."""
    brand = (ROOT / "tools/portal.html").read_text(encoding="utf-8")
    svg = brand[brand.index("<svg "):brand.index("</svg>") + 6]
    icon = svg.replace("<svg ", '<svg xmlns="http://www.w3.org/2000/svg" ', 1)
    data = b64encode(icon.encode()).decode("ascii")
    link = f'<link rel="icon" type="image/svg+xml" href="data:image/svg+xml;base64,{data}">'
    for file in site.rglob("*.html"):
        page = file.read_text(encoding="utf-8")
        if '<link rel="icon"' in page:
            continue
        page = page.replace("<title>", link + "\n<title>", 1)
        if file.name == "report.html":
            page = page.replace('<div class="brand">',
                                '<div class="brand"><a href="../index.html" title="返回实验首页" '
                                'aria-label="返回实验首页">', 1).replace("</svg>", "</svg></a>", 1)
        file.write_text(page, encoding="utf-8", newline="\n")


def bundle(dest, media, cc):
    site, release = dest / "site", dest / "release"
    site.mkdir()
    release.mkdir()
    build(site, cc)
    source = {NAME + "/" + k.as_posix(): v for k, v in files(SOURCE).items()}
    if any(k.endswith((".exe", ".dll", ".key", ".env")) for k in source):
        raise ValueError("Unexpected binary or local file in the skill")
    source["LICENSE"] = (ROOT / "LICENSE").read_bytes()
    pack(release / (NAME + "-skill.zip"), source)
    # The no-install archive does not require a network connection or a player.
    replay = {"replay/" + k.as_posix(): v for k, v in files(site).items()}
    replay["replay/LICENSE"] = source["LICENSE"]
    pack(release / (NAME + "-replay.zip"), replay)

    if media:
        for name in (NAME + ".mp4", "captions.srt", "captions.vtt", "poster.jpg"):
            file = media / name
            if not file.is_file() or file.is_symlink() or file.stat().st_size < 16:
                raise ValueError(f"Missing public media: {file}")
            shutil.copyfile(file, site / name)
            if file.suffix in {".mp4", ".srt"}:
                shutil.copyfile(file, release / name)
        shutil.copyfile(ROOT / "tools/video.html", site / "video.html")
        page = (site / "index.html").read_text(encoding="utf-8")
        button = '<a class="btn secondary" href="video.html">观看演示 <span>▷</span></a>'
        if page.count("<!-- WATCH -->") != 1:
            raise ValueError("Portal template changed")
        (site / "index.html").write_text(page.replace("<!-- WATCH -->", button), encoding="utf-8", newline="\n")

    decorate_site(site)
    (site / ".nojekyll").touch()
    shutil.copyfile(ROOT / "LICENSE", site / "LICENSE")
    checksums = "".join(f"{sha256(p.read_bytes()).hexdigest()}  {p.name}\n" for p in sorted(release.iterdir()))
    (release / "SHA256SUMS.txt").write_text(checksums, encoding="ascii", newline="\n")
    print("Packaged", dest)


if __name__ == "__main__":
    utf8_console()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--media", type=Path, help="optional directory of approved video assets")
    parser.add_argument("--cc", default=os.getenv("CC", "gcc"))
    args = parser.parse_args()
    bundle(new_folder(args.out), args.media, args.cc)
