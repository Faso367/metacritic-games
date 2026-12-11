import os
import sys
from pathlib import Path

from .enrichment_common import EnrichmentError, positive_int, run_process


class SpeechRecognition:
    def __init__(self) -> None:
        model = os.getenv("ENRICHMENT_ASR_MODEL", "").strip()
        self._model = Path(model).expanduser().resolve() if model else None
        self._timeout = positive_int("ENRICHMENT_ASR_TIMEOUT", 7200)
        self._cpu_threads = positive_int("ENRICHMENT_ASR_THREADS", 4)

    def check_model(self) -> None:
        if self._model is None or not (self._model / "model.bin").is_file():
            raise EnrichmentError("No subtitles; ENRICHMENT_ASR_MODEL must point to a local Whisper model")

    async def transcribe(self, audio: Path) -> str:
        return await run_process(
            [sys.executable, "-m", __name__, str(self._model), str(audio), str(self._cpu_threads)],
            self._timeout,
            "faster-whisper transcription",
        )


if __name__ == "__main__":
    from faster_whisper import WhisperModel

    model_dir, audio_path, cpu_threads = sys.argv[1:]
    model = WhisperModel(
        model_dir, device="cpu", compute_type="int8", cpu_threads=int(cpu_threads), local_files_only=True
    )
    if not model.model.is_multilingual:
        raise EnrichmentError("ENRICHMENT_ASR_MODEL must be a multilingual Whisper model")
    segments, _ = model.transcribe(audio_path, task="transcribe", vad_filter=True)
    for segment in segments:
        print(segment.text.strip())
