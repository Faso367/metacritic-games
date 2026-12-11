from pathlib import Path
from tempfile import TemporaryDirectory

from .enrichment_asr import SpeechRecognition
from .enrichment_model import RussianText
from .enrichment_youtube import YouTube


class EnrichmentSource:
    def __init__(self) -> None:
        self._text = RussianText()
        self._youtube = YouTube()
        self._speech = SpeechRecognition()

    async def summarize(self, reviews: list[str]) -> str | None:
        return await self._text.reviews(reviews)

    async def letsplay(self, title: str) -> dict[str, str] | None:
        title = title.strip()
        if not title:
            return None

        for candidate in await self._youtube.search(title):
            if candidate.views is None:
                continue
            video = candidate.details or await self._youtube.details(candidate.id)
            if not video.accessible or video.explicitly_not_letsplay(title):
                continue
            if await self._text.exclude_video(title, video):
                continue

            transcript = await self._youtube.captions(video)
            if not transcript:
                self._speech.check_model()
                with TemporaryDirectory(prefix="metacritic-audio-") as temp_dir:
                    audio = await self._youtube.download_audio(video, Path(temp_dir))
                    transcript = await self._speech.transcribe(audio)

            if not transcript or not await self._text.verify_letsplay(title, video, transcript):
                continue

            return {
                "url": video.url,
                "title": video.title,
                "summary": await self._text.letsplay_summary(title, transcript),
                "transcript": transcript,
            }
        return None
