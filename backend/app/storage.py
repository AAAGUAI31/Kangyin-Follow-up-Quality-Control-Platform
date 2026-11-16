import hashlib
import os
import uuid
import time
from pathlib import Path
from fastapi import HTTPException

class LocalStorage:
    def __init__(self):
        self.root = Path(os.environ.get("AUDIO_ROOT", "/data/audio")).resolve()
        self.tmp = Path(os.environ.get("UPLOAD_TMP_ROOT", "/data/uploads_tmp")).resolve()
        self.root.mkdir(parents=True, exist_ok=True)
        self.tmp.mkdir(parents=True, exist_ok=True)

    def path(self, key):
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root):
            raise HTTPException(400, "无效音频路径")
        return path

    async def save(self, upload, record_id, expected_hash, mime, created_at):
        limit = int(os.environ.get("MAX_AUDIO_MB", "100")) * 1024 * 1024
        suffix = {"audio/webm": ".webm", "video/webm": ".webm", "audio/ogg": ".ogg", "audio/mp4": ".m4a", "audio/wav": ".wav", "audio/mpeg": ".mp3"}[mime]
        target_key = created_at.strftime("%Y/%m/") + record_id + suffix
        target = self.path(target_key)
        temp = self.tmp / (record_id + "." + uuid.uuid4().hex + ".part")
        lock = self.tmp / (record_id + ".lock")
        try:
            lock_fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > 900:
                    lock.unlink()
                    lock_fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
                else:
                    raise HTTPException(409, "此录音正在上传，请稍后重试")
            except FileNotFoundError:
                raise HTTPException(409, "此录音正在上传，请稍后重试")
        os.close(lock_fd)
        digest = hashlib.sha256()
        size = 0
        try:
            if target.exists():
                existing = hashlib.sha256()
                with target.open("rb") as audio:
                    for chunk in iter(lambda: audio.read(1024 * 1024), b""):
                        existing.update(chunk)
                if existing.hexdigest() != expected_hash.lower():
                    raise HTTPException(409, "已有不同音频，不可覆盖")
                return target_key, target.stat().st_size
            with temp.open("wb") as out:
                while chunk := await upload.read(1024 * 1024):
                    size += len(chunk)
                    if size > limit:
                        raise HTTPException(413, "音频超过大小限制")
                    digest.update(chunk)
                    out.write(chunk)
                    os.utime(lock, None)
                out.flush()
                os.fsync(out.fileno())
            if size == 0 or digest.hexdigest() != expected_hash.lower():
                raise HTTPException(422, "音频大小或 SHA-256 不匹配")
            target.parent.mkdir(parents=True, exist_ok=True)
            os.replace(temp, target)
            return target_key, size
        finally:
            temp.unlink(missing_ok=True)
            lock.unlink(missing_ok=True)

