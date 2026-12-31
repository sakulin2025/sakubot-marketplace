"""Permanent media store for keyword_reply: images/stickers and ffmpeg audio-to-voice conversion."""
from __future__ import annotations

import asyncio
import json
from pathlib import Path
import re
import shutil
import tempfile
import time
import uuid
from typing import Any

from PIL import Image, UnidentifiedImageError
from sakubot.artifacts import media_url as sakubot_media_url

_MEDIA_ID_RE = re.compile(r"^[0-9a-f]{12,32}$")

_IMAGE_FORMAT_MAP: dict[str, tuple[str, str]] = {
    "PNG": ("png", "image/png"),
    "JPEG": ("jpg", "image/jpeg"),
    "GIF": ("gif", "image/gif"),
    "WEBP": ("webp", "image/webp"),
}


def _safe_filename(name: str, default: str) -> str:
    cleaned = Path(str(name or "")).name.strip()
    cleaned = re.sub(r"[\x00-\x1f/\\<>:\"|?*]+", "_", cleaned)
    return cleaned[:120] or default


def _is_silk_header(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            head = fh.read(16)
    except OSError:
        return False
    return head.startswith(b"#!SILK_V3") or head.startswith(b"\x02#!SILK_V3")


async def _run_exec(*args: str) -> tuple[int, bytes, bytes]:
    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await proc.communicate()
    return int(proc.returncode or 0), stdout, stderr


async def _probe_audio(path: Path) -> tuple[bool, float]:
    """Return (has_audio_stream, duration_seconds) via ffprobe."""
    ffprobe = shutil.which("ffprobe")
    if not ffprobe:
        raise RuntimeError("系统缺少 ffprobe，无法解析上传的音频")
    code, out, _err = await _run_exec(
        ffprobe,
        "-v",
        "error",
        "-select_streams",
        "a:0",
        "-show_entries",
        "stream=codec_type,duration:format=duration",
        "-of",
        "json",
        str(path),
    )
    if code != 0:
        return False, 0.0
    try:
        info = json.loads(out.decode("utf-8", errors="replace"))
    except ValueError:
        return False, 0.0
    streams = info.get("streams") or []
    if not streams:
        return False, 0.0
    duration = 0.0
    for raw in (streams[0].get("duration"), (info.get("format") or {}).get("duration")):
        try:
            val = float(raw)
            if val > 0:
                duration = round(val, 2)
                break
        except (TypeError, ValueError):
            continue
    return True, duration


def _inspect_and_finalize_image(tmp_path: Path, dest_dir: Path, media_id: str) -> dict[str, Any]:
    """Validate an uploaded image via Pillow without re-encoding animated GIF/WebP."""
    try:
        with Image.open(tmp_path) as img:
            fmt = (img.format or "").upper()
            width, height = img.size
            animated = bool(getattr(img, "is_animated", False) or getattr(img, "n_frames", 1) > 1)
            if fmt in _IMAGE_FORMAT_MAP:
                ext, mime = _IMAGE_FORMAT_MAP[fmt]
                dest = dest_dir / f"{media_id}.{ext}"
                shutil.move(str(tmp_path), str(dest))
            elif fmt in ("BMP", "TIFF", "ICO"):
                ext, mime = "png", "image/png"
                dest = dest_dir / f"{media_id}.{ext}"
                converted_tmp = dest_dir / f".conv_{media_id}.png"
                try:
                    img.save(converted_tmp, format="PNG")
                    converted_tmp.replace(dest)
                finally:
                    converted_tmp.unlink(missing_ok=True)
                tmp_path.unlink(missing_ok=True)
            else:
                raise ValueError(f"不支持的图片格式：{fmt or '未知'}（请使用 PNG/JPG/GIF/WebP）")
    except ValueError:
        raise
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("上传的文件不是有效的图片或表情包") from exc

    return {
        "filename": dest.name,
        "mime": mime,
        "size": dest.stat().st_size,
        "width": int(width),
        "height": int(height),
        "animated": animated,
    }


class MediaStore:
    """Stores permanent plugin media files and publishes fresh SakuBot artifact URLs on demand."""

    def __init__(self, plugin: Any) -> None:
        self.plugin = plugin
        self.runtime = plugin.runtime
        self.media_dir = plugin.data_dir / "media"
        self.media_dir.mkdir(parents=True, exist_ok=True)
        self.index_path = self.media_dir / "index.json"
        self._lock = asyncio.Lock()
        self._assets: dict[str, dict[str, Any]] = self._load_index()
        # media_id -> (relative '/api/artifacts/<token>', expires_ts)
        self._artifact_cache: dict[str, tuple[str, float]] = {}

    def _load_index(self) -> dict[str, dict[str, Any]]:
        if not self.index_path.exists():
            return {}
        try:
            raw = json.loads(self.index_path.read_text(encoding="utf-8-sig"))
            if isinstance(raw, dict):
                return {
                    k: v
                    for k, v in raw.items()
                    if isinstance(k, str) and isinstance(v, dict) and (self.media_dir / str(v.get("filename", ""))).is_file()
                }
        except Exception:
            pass
        return {}

    def _save_index(self) -> None:
        self.runtime.config.atomic(
            self.index_path,
            json.dumps(self._assets, ensure_ascii=False, indent=2) + "\n",
        )

    def get(self, media_id: str) -> dict[str, Any] | None:
        mid = str(media_id or "").strip()
        if not mid or not _MEDIA_ID_RE.fullmatch(mid):
            return None
        asset = self._assets.get(mid)
        if not asset:
            return None
        path = self.media_dir / asset["filename"]
        if not path.is_file():
            return None
        return asset

    def file_path(self, media_id: str) -> Path | None:
        asset = self.get(media_id)
        if not asset:
            return None
        return self.media_dir / asset["filename"]

    def preview_url(self, media_id: str) -> str:
        """Return a same-origin '/api/artifacts/<token>' URL for Web UI preview (CSP-safe)."""
        asset = self.get(media_id)
        if not asset:
            return ""
        now = time.time()
        cached = self._artifact_cache.get(media_id)
        if cached and cached[1] - now > 3600:
            token = cached[0].removeprefix("/api/artifacts/")
            if (self.runtime.config.root / "artifacts" / token / "content").is_file():
                return cached[0]

        path = self.media_dir / asset["filename"]
        published = self.plugin.artifact(path, asset["filename"])
        url = str(published["url"])
        expires = float(published["expires"])
        self._artifact_cache[media_id] = (url, expires)
        return url

    def qq_url(self, media_id: str) -> str:
        """Return an internal URL reachable by NapCat/SnowLuma via sakubot.artifacts.media_url."""
        rel = self.preview_url(media_id)
        if not rel:
            raise ValueError("关联的图片或语音文件已不存在，请重新上传")
        return sakubot_media_url(rel)

    def describe(self, media_id: str) -> dict[str, Any] | None:
        asset = self.get(media_id)
        if not asset:
            return None
        return {
            **asset,
            "preview_url": self.preview_url(media_id),
        }

    def catalog(self) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        for mid in list(self._assets.keys()):
            desc = self.describe(mid)
            if desc:
                result[mid] = desc
        return result

    async def save_stream(self, request: Any, *, kind: str, original_name: str = "") -> dict[str, Any]:
        """Stream an upload to a temporary file (no plugin size cap), validate/convert, then commit."""
        if kind not in ("image", "voice"):
            raise ValueError("媒体类型仅支持 image 或 voice")

        media_id = uuid.uuid4().hex[:16]
        tmp_fd, tmp_name = tempfile.mkstemp(prefix=f".upload_{media_id}_", dir=str(self.media_dir))
        tmp_path = Path(tmp_name)
        total_bytes = 0
        try:
            with open(tmp_fd, "wb") as fh:
                async for chunk in request.stream():
                    if chunk:
                        fh.write(chunk)
                        total_bytes += len(chunk)
            if total_bytes == 0:
                raise ValueError("上传的文件为空")

            if kind == "image":
                display_name = _safe_filename(original_name, "sticker.png")
                meta = await asyncio.to_thread(_inspect_and_finalize_image, tmp_path, self.media_dir, media_id)
                asset = {
                    "id": media_id,
                    "kind": "image",
                    "original_name": display_name,
                    "created_at": time.time(),
                    **meta,
                }
            else:
                display_name = _safe_filename(original_name, "voice.mp3")
                asset = await self._finalize_voice(tmp_path, media_id, display_name)

            async with self._lock:
                self._assets[media_id] = asset
                self._save_index()
            return self.describe(media_id) or asset
        finally:
            tmp_path.unlink(missing_ok=True)

    async def _finalize_voice(self, tmp_path: Path, media_id: str, display_name: str) -> dict[str, Any]:
        """Convert any uploaded audio into a QQ-compatible mono 24kHz MP3 voice clip (or keep raw SILK)."""
        if _is_silk_header(tmp_path):
            dest = self.media_dir / f"{media_id}.silk"
            shutil.move(str(tmp_path), str(dest))
            return {
                "id": media_id,
                "kind": "voice",
                "filename": dest.name,
                "original_name": display_name,
                "mime": "audio/silk",
                "size": dest.stat().st_size,
                "duration": 0.0,
                "converted_from": "",
                "created_at": time.time(),
            }

        has_audio, src_duration = await _probe_audio(tmp_path)
        if not has_audio:
            raise ValueError("未检测到有效音轨，请上传音频文件（如 MP3/WAV/M4A/OGG/FLAC/AAC/AMR）")

        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise RuntimeError("系统缺少 ffmpeg，无法将音频转换为语音格式")

        out_tmp = self.media_dir / f".voice_{media_id}.mp3"
        dest = self.media_dir / f"{media_id}.mp3"
        try:
            code, _out, err = await _run_exec(
                ffmpeg,
                "-y",
                "-v",
                "error",
                "-i",
                str(tmp_path),
                "-vn",
                "-ac",
                "1",
                "-ar",
                "24000",
                "-b:a",
                "64k",
                "-f",
                "mp3",
                str(out_tmp),
            )
            if code != 0 or not out_tmp.is_file() or out_tmp.stat().st_size == 0:
                detail = err.decode("utf-8", errors="replace").strip().splitlines()
                hint = detail[-1][:160] if detail else "转码失败"
                raise ValueError(f"音频转 QQ 语音失败：{hint}")

            _, out_duration = await _probe_audio(out_tmp)
            out_tmp.replace(dest)
            src_ext = Path(display_name).suffix.lstrip(".").lower()
            return {
                "id": media_id,
                "kind": "voice",
                "filename": dest.name,
                "original_name": display_name,
                "mime": "audio/mpeg",
                "size": dest.stat().st_size,
                "duration": out_duration or src_duration,
                "converted_from": src_ext if src_ext and src_ext != "mp3" else "",
                "created_at": time.time(),
            }
        finally:
            out_tmp.unlink(missing_ok=True)

    async def delete(self, media_id: str) -> bool:
        mid = str(media_id or "").strip()
        async with self._lock:
            asset = self._assets.pop(mid, None)
            if not asset:
                return False
            (self.media_dir / asset["filename"]).unlink(missing_ok=True)
            self._artifact_cache.pop(mid, None)
            self._save_index()
            return True

    async def prune_unused(self, referenced_ids: set[str], *, grace_seconds: float = 600.0) -> int:
        now = time.time()
        removed = 0
        async with self._lock:
            for mid, asset in list(self._assets.items()):
                if mid in referenced_ids:
                    continue
                if now - float(asset.get("created_at") or 0) < grace_seconds:
                    continue
                (self.media_dir / asset["filename"]).unlink(missing_ok=True)
                self._assets.pop(mid, None)
                self._artifact_cache.pop(mid, None)
                removed += 1
            if removed:
                self._save_index()
        return removed
