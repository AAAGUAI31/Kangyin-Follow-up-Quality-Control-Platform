"""Outbound FunASR client. Run separately from the production DB worker."""
import hashlib
import json
import os
import sys
import tempfile
import threading
import time
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

from .asr_worker import FunASRServerTranscriber


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


class Client:
    def __init__(self):
        self.url = os.environ["REMOTE_ASR_URL"].rstrip("/")
        parsed = urlsplit(self.url)
        if parsed.scheme != "https" and not (
            parsed.scheme == "http" and parsed.hostname == "127.0.0.1"
        ):
            raise ValueError("Use HTTPS or an SSH loopback tunnel")
        self.token = os.environ["REMOTE_ASR_TOKEN"]
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def call(self, action, job=None, body=None, path=None):
        headers = {"Authorization": "Bearer " + self.token, "Content-Type": "application/json"}
        if job:
            headers["X-Lease"] = job["lease"]
            action = job["id"] + "/" + action
        request = urllib.request.Request(self.url + "/api/v1/worker/" + action,
            None if path else json.dumps(body or {}).encode(), headers)
        with self.opener.open(request, timeout=90) as response:
            if not path:
                return json.load(response)
            digest = hashlib.sha256()
            with path.open("wb") as audio:
                while chunk := response.read(65536):
                    audio.write(chunk)
                    digest.update(chunk)
            if digest.hexdigest() != job["sha256"]:
                raise ValueError("Invalid audio digest")

    def run_one(self, transcriber):
        job = self.call("claim")
        if not job:
            return False
        stop = threading.Event()

        def heartbeat():
            while not stop.wait(60):
                try:
                    self.call("heartbeat", job)
                except OSError:
                    return

        threading.Thread(target=heartbeat, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as folder:
                path = Path(folder) / "input.audio"
                self.call("audio", job, path=path)
                result = transcriber.transcribe(path)
            self.call("complete", job, result)
            return True
        except Exception:
            self.call("fail", job)
            raise
        finally:
            stop.set()


if __name__ == "__main__":
    client = Client()
    server = FunASRServerTranscriber()
    if "--once" in sys.argv:
        sys.exit(0 if client.run_one(server) else 2)
    while True:
        try:
            if not client.run_one(server):
                time.sleep(10)
        except Exception as exc:
            print("Remote transcription retry:", type(exc).__name__, flush=True)
            time.sleep(30)
