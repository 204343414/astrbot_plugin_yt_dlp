#!/usr/bin/env python3
"""Build a release from test source plus formal master metadata and README."""

import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE_REF = "origin/test"
PLUGIN_NAME = "astrbot_plugin_yt_dlp"
OUTPUT = ROOT / "dist" / f"{PLUGIN_NAME}.zip"
MAX_BYTES = 16 * 1024 * 1024
FORMAL_FILES = {"metadata.yaml", "README.md"}
EXCLUDED_PREFIXES = (
    ".git/",
    ".github/",
    "__pycache__/",
    "dist/",
    "scripts/",
    "tests/",
)


def git_output(*args: str) -> bytes:
    completed = subprocess.run(
        ["git", *args],
        cwd=ROOT,
        capture_output=True,
        check=False,
    )
    if completed.returncode != 0:
        detail = completed.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"git {' '.join(args)} 失败: {detail}")
    return completed.stdout


def source_files() -> list[str]:
    raw = git_output("ls-tree", "-r", "--name-only", SOURCE_REF)
    paths = []
    for path in raw.decode("utf-8").splitlines():
        if path in FORMAL_FILES or path == ".gitignore":
            continue
        if path.startswith(EXCLUDED_PREFIXES):
            continue
        paths.append(path)
    return paths


def main() -> int:
    git_output("rev-parse", "--verify", SOURCE_REF)
    files = source_files()
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.unlink(missing_ok=True)

    with zipfile.ZipFile(OUTPUT, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in files:
            payload = git_output("show", f"{SOURCE_REF}:{path}")
            archive.writestr(f"{PLUGIN_NAME}/{path}", payload)

        for path in sorted(FORMAL_FILES):
            local = ROOT / path
            if not local.is_file():
                raise FileNotFoundError(f"master 缺少正式文件: {path}")
            archive.writestr(f"{PLUGIN_NAME}/{path}", local.read_bytes())

    size = OUTPUT.stat().st_size
    if size > MAX_BYTES:
        OUTPUT.unlink(missing_ok=True)
        raise RuntimeError(f"构建产物 {size} 字节，超过 16MB 上限")

    sys.stdout.write(
        f"source={SOURCE_REF} files={len(files) + len(FORMAL_FILES)} output={OUTPUT} size={size}\n"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
