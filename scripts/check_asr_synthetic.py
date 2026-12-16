"""Check the configured FunASR server with synthetic audio only."""
import subprocess
import tempfile
from pathlib import Path

from app.workers.asr_worker import FunASRServerTranscriber

with tempfile.TemporaryDirectory() as folder:
    audio = Path(folder) / "test.wav"
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi", "-i",
        "sine=frequency=440:duration=1", "-ac", "1", "-ar", "16000", str(audio)], check=True)
    result = FunASRServerTranscriber().transcribe(audio)
    assert isinstance(result["full_text"], str)
    assert result["model"].startswith("funasr-server:")
    print("PASS: FunASR server accepted synthetic WAV")
