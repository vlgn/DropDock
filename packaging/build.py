"""Build the portable desktop packages on Linux with uv, Zig, tar and zip."""
import os
import plistlib
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, Qt
from PySide6.QtGui import QImage, QPainter
from PySide6.QtSvg import QSvgRenderer

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".cache"
DIST = ROOT / "dist"
TARGETS = {
    "Windows-x64": ("windows-x86_64-none", "x86_64-pc-windows-msvc"),
    "Linux-x64": ("linux-x86_64-gnu", "x86_64-manylinux_2_34"),
    "macOS-Apple": ("macos-aarch64-none", "aarch64-apple-darwin"),
    "macOS-Intel": ("macos-x86_64-none", "x86_64-apple-darwin"),
}


def run(*args, cwd=ROOT):
    subprocess.run(args, cwd=cwd, check=True)


def relocate_python(config, runtime):
    # uv embeds the absolute build directory in Unix Python's configuration.
    source = config.read_text().replace(str(runtime), "@PYTHON_ROOT@")
    temp = config.with_suffix(".tmp")
    temp.write_text(source + """
import sys
for key, value in build_time_vars.items():
    if isinstance(value, str):
        build_time_vars[key] = value.replace("@PYTHON_ROOT@", sys.base_prefix)
""")
    temp.replace(config)


def icon(size):
    img = QImage(size, size, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    with QPainter(img) as painter:
        QSvgRenderer(str(ROOT / "ui/logo.svg")).render(painter)
    buf = QBuffer()
    buf.open(QIODevice.WriteOnly)
    img.save(buf, "PNG")
    return bytes(buf.data())


def windows_launcher(zig, folder):
    png = icon(256)
    header = struct.pack("<HHHBBBBHHII", 0, 1, 1, 0, 0, 0, 0, 1, 32, len(png), 22)
    (CACHE / "logo.ico").write_bytes(header + png)
    (CACHE / "app.rc").write_text('1 ICON "logo.ico"\n')
    run(zig, "cc", "-target", "x86_64-windows-gnu", "-O2", "-s", "-municode",
        "-Wl,--subsystem,windows", ROOT / "packaging/windows.c", "app.rc",
        "-o", folder / "DropDock.exe", cwd=CACHE)


def unix_launcher(zig, folder, platform):
    if platform.startswith("macos"):
        target = platform.split("-")[1] + "-macos.14.0"
        contents = folder.parent
        binary = contents / "MacOS/DropDock"
        binary.parent.mkdir()
        info = dict(CFBundleExecutable="DropDock", CFBundleName="DropDock", CFBundleDisplayName="DropDock",
                    CFBundleIdentifier="app.dropdock.Desktop", CFBundlePackageType="APPL",
                    CFBundleShortVersionString="1.2.0", CFBundleVersion="4", CFBundleIconFile="DropDock.icns",
                    LSMinimumSystemVersion="14.0", NSHighResolutionCapable=True)
        (contents / "Info.plist").write_bytes(plistlib.dumps(info))
        png = icon(512)
        (folder / "DropDock.icns").write_bytes(struct.pack(">4sI4sI", b"icns", len(png)+16, b"ic09", len(png)+8) + png)
    else:
        target = "x86_64-linux-musl"
        binary = folder / "DropDock"
    run(zig, "cc", "-target", target, "-Os", "-s", "packaging/unix.c", "-o", binary)


def build(target, stage):
    print("Building", target, flush=True)
    platform, wheels = TARGETS[target]
    python = "cpython-3.14.7-" + platform
    runtime = CACHE / "runtime" / python
    if not runtime.exists():
        run("uv", "python", "install", "--no-bin", "--install-dir", runtime.parent, "--no-registry", python)
    win = platform.startswith("windows")
    mac = platform.startswith("macos")
    folder = stage / ("DropDock.app/Contents/Resources" if mac else "DropDock")
    app = folder / "app"
    app.mkdir(parents=True)
    zig = CACHE / "tools/ziglang/zig"
    if not zig.exists():
        run("uv", "pip", "install", "--target", CACHE / "tools", "ziglang==0.14.1")
    if win:
        windows_launcher(zig, folder)
    else:
        unix_launcher(zig, folder, platform)
    for name in ("dropdock.py", "downloads.py", "duplicates.py", "engine.py", "file_history.py", "legacy.py", "sorter.py",
                 "LICENSE", "requirements.txt", "README.md", "README.ru.md"):
        shutil.copy2(ROOT / name, app)
    shutil.copytree(ROOT / "ui", app / "ui")
    shutil.copytree(runtime, folder / "runtime", symlinks=True, copy_function=os.link,
                    ignore=shutil.ignore_patterns("python", "__pycache__", "pip", "pip-*.dist-info", "pip3*"))
    packages = folder / "runtime" / ("Lib" if win else "lib/python3.14") / "site-packages"
    for config in packages.parent.glob("_sysconfigdata_*.py"):
        relocate_python(config, runtime)
    install = ("uv", "pip", "install", "-q", "--only-binary=:all:", "--python-platform", wheels,
               "--python-version", "3.14", "--target")
    run(*install, packages, "-r", "requirements.txt")
    (packages / ".lock").unlink(missing_ok=True)
    # uv's command-line entry points reference the build machine's Python.
    (packages / "bin").rename(stage / "unused-scripts")
    run(*install, stage / "tools", "portable-ffmpeg-full==0.5.0")
    media = app / "media"
    with tarfile.open(stage / "tools/portable_ffmpeg_full/ffmpeg.tar.xz") as source:
        source.extractall(media, filter="data")
    for binary in ("ffmpeg", "ffprobe"):
        (media / (binary + (".exe" if win else ""))).chmod(0o755)
    if not win and not mac:
        archive = f"DropDock-{target}.tar.gz"
        run("tar", "--owner=0", "--group=0", "--numeric-owner", "-czf", archive, "DropDock", cwd=stage)
    else:
        archive = f"DropDock-{target}.zip"
        run("zip", "-q", "-1", "-yr", archive, "DropDock.app" if mac else "DropDock", cwd=stage)
    (stage / archive).replace(DIST / archive)
    print("Created", DIST / archive, flush=True)


if __name__ == "__main__":
    CACHE.mkdir(exist_ok=True)
    DIST.mkdir(exist_ok=True)
    os.environ.update(UV_CACHE_DIR=str(CACHE), MACOSX_DEPLOYMENT_TARGET="14.0",
                      ZIG_GLOBAL_CACHE_DIR=str(CACHE / "zig-cache"), ZIG_LOCAL_CACHE_DIR=str(CACHE / "zig-local"))
    for name in sys.argv[1:] or TARGETS:
        with tempfile.TemporaryDirectory(dir=CACHE) as stage:
            build(name, Path(stage))
