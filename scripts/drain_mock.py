"""Drain fictional test jobs with Mock ASR while the normal worker is stopped."""
from app.workers.asr_worker import claim, process, MockTranscriber

def main():
    transcriber = MockTranscriber()
    count = 0
    while item := claim():
        process(transcriber, *item)
        count += 1
    print(f"Mock ASR drained {count} jobs")

if __name__ == "__main__": main()
