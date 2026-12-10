"""Isolated yt-dlp process used by the AstrBot plugin.

The worker owns all yt-dlp imports for its lifetime. The parent communicates via
newline-delimited JSON on stdin/stdout, so replacing yt-dlp only requires
replacing this process rather than restarting AstrBot.
"""

import argparse
import json
import sys
import traceback
from pathlib import Path


def _respond(payload: dict) -> None:
    sys.stdout.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def _load_yt_dlp(runtime_dir: Path):
    marker = runtime_dir / ".ready"
    if marker.is_file():
        sys.path.insert(0, str(runtime_dir))
    import yt_dlp

    return yt_dlp


def _module_file(yt_dlp) -> str:
    return str(Path(yt_dlp.__file__).resolve()) if yt_dlp.__file__ else ""


def _run_request(yt_dlp, action: str, payload: dict) -> dict:
    if action == "version":
        version = str(getattr(getattr(yt_dlp, "version", None), "__version__", "") or "unknown")
        return {
            "version": version,
            "module_file": _module_file(yt_dlp),
            "python": sys.executable,
        }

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
    for raw_line in sys.stdin:
        request_id = ""
        try:
            request = json.loads(raw_line)
            request_id = str(request.get("id") or "")
            action = str(request.get("action") or "")
            payload = request.get("payload") or {}
            if not isinstance(payload, dict):
                raise ValueError("payload 必须是对象")

            if yt_dlp is None:
                yt_dlp = _load_yt_dlp(runtime_dir)
            result = _run_request(yt_dlp, action, payload)
            _respond({"id": request_id, "ok": True, "result": result})
        except BaseException as exc:
            traceback.print_exc(file=sys.stderr)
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
