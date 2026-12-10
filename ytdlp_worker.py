"""Isolated yt-dlp process used by the AstrBot plugin.

The worker owns all yt-dlp imports for its lifetime. The parent communicates via
newline-delimited JSON on stdin/stdout, so replacing yt-dlp only requires
replacing this process rather than restarting AstrBot.
"""

import argparse
import json
import logging
import os
import sys
import time
from pathlib import Path

_PROTOCOL_INPUT = sys.stdin.buffer
# Keep the inherited stdout pipe for protocol responses, then point fd 1 at
# stderr. This catches both print() and low-level os.write(1, ...) noise from
# yt-dlp or helper libraries.
_PROTOCOL_FD = os.dup(sys.stdout.fileno())
os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
_PROTOCOL_OUTPUT = os.fdopen(_PROTOCOL_FD, "wb", buffering=0)
sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
sys.stdout = sys.stderr

logger = logging.getLogger("astrbot.ytdlp_worker")
logger.setLevel(logging.INFO)
logger.propagate = False
_handler = logging.StreamHandler(sys.stderr)
_handler.setFormatter(logging.Formatter("[yt-dlp-worker] %(asctime)s %(levelname)s %(message)s"))
logger.addHandler(_handler)


def _respond(payload: dict) -> None:
    encoded = (json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n").encode(
        "utf-8"
    )
    _PROTOCOL_OUTPUT.write(encoded)
    _PROTOCOL_OUTPUT.flush()


def _load_yt_dlp(runtime_dir: Path):
    marker = runtime_dir / ".ready"
    if marker.is_file():
        sys.path.insert(0, str(runtime_dir))
    logger.info("加载 yt-dlp runtime_dir=%s private=%s", runtime_dir, marker.is_file())
    import yt_dlp

    return yt_dlp


def _module_file(yt_dlp) -> str:
    return str(Path(yt_dlp.__file__).resolve()) if yt_dlp.__file__ else ""


def _run_request(yt_dlp, action: str, payload: dict) -> dict:
    if action == "version":
        version = str(getattr(getattr(yt_dlp, "version", None), "__version__", "") or "unknown")
        result = {
            "version": version,
            "module_file": _module_file(yt_dlp),
            "python": sys.executable,
        }
        logger.info(
            "版本 version=%s module=%s python=%s",
            result["version"],
            result["module_file"],
            result["python"],
        )
        return result

    url = str(payload.get("url") or "").strip()
    options = payload.get("options") or {}
    if not url or not isinstance(options, dict):
        raise ValueError("worker 请求缺少 URL 或 options")

    with yt_dlp.YoutubeDL(options) as ydl:
        if action == "extract":
            info = ydl.extract_info(url, download=False)
            return {"info": ydl.sanitize_info(info)}

        if action == "download":
            info = ydl.extract_info(url, download=True)
            requested = info.get("requested_downloads") or []
            candidates = [
                item.get("filepath")
                for item in requested
                if isinstance(item, dict) and item.get("filepath")
            ]
            candidates.append(info.get("filepath"))
            candidates.append(ydl.prepare_filename(info))
            return {
                "info": ydl.sanitize_info(info),
                "candidates": [item for item in candidates if item],
            }

    raise ValueError(f"未知 worker 动作: {action}")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runtime-dir", required=True)
    args = parser.parse_args()

    runtime_dir = Path(args.runtime_dir).resolve()
    yt_dlp = None
    logger.info("进程启动 pid=%s python=%s", os.getpid(), sys.executable)
    for raw_line in _PROTOCOL_INPUT:
        request_id = ""
        started = time.monotonic()
        action = ""
        try:
            request = json.loads(raw_line)
            request_id = str(request.get("id") or "")
            action = str(request.get("action") or "")
            payload = request.get("payload") or {}
            if not isinstance(payload, dict):
                raise ValueError("payload 必须是对象")

            logger.info("任务开始 request=%s action=%s", request_id, action)
            if yt_dlp is None:
                yt_dlp = _load_yt_dlp(runtime_dir)
            result = _run_request(yt_dlp, action, payload)
            _respond({"id": request_id, "ok": True, "result": result})
            logger.info(
                "任务完成 request=%s action=%s elapsed=%.2fs",
                request_id,
                action,
                time.monotonic() - started,
            )
        except BaseException as exc:
            logger.exception(
                "任务失败 request=%s action=%s elapsed=%.2fs",
                request_id,
                action,
                time.monotonic() - started,
            )
            _respond(
                {
                    "id": request_id,
                    "ok": False,
                    "error_type": type(exc).__name__,
                    "error": str(exc) or repr(exc),
                }
            )
            if isinstance(exc, (KeyboardInterrupt, SystemExit)):
                return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
