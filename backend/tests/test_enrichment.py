import asyncio
import json
from unittest.mock import AsyncMock, Mock

import httpx
import pytest

from metacritic_games.infrastructure.sources.enrichment import EnrichmentSource
from metacritic_games.infrastructure.sources.enrichment_common import EnrichmentError
from metacritic_games.infrastructure.sources.enrichment_youtube import SearchHit, Video


def test_summarize_uses_configured_chat_completions_for_each_review_group(monkeypatch):
    requests = []
    answers = iter([
        "Критики хвалят боевую систему и возможности игрока в бою. Большинство игроков отмечают сложность.",
        "Претензии критиков касаются просадок частоты кадров.",
    ])
    client_type = httpx.AsyncClient

    def handler(request):
        assert request.url == "http://127.0.0.1:12300/v1/chat/completions"
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{
            "finish_reason": "stop", "message": {"content": json.dumps({"text": next(answers)})},
        }]})

    monkeypatch.setenv("ENRICHMENT_LLM_URL", "http://127.0.0.1:12300/v1/")
    monkeypatch.setenv("ENRICHMENT_LLM_MODEL", "local-test")
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client_type(transport=httpx.MockTransport(handler), **kw))
    source = EnrichmentSource()

    assert asyncio.run(source.summarize([" ", "9/10"])) is None
    assert asyncio.run(source.summarize(["The combat is great."])) == (
        "Авторы отзывов хвалят боевую систему и возможности игрока в бою. Большинство авторов отзывов отмечают сложность."
    )
    assert asyncio.run(source.summarize(["デッキで重い。", "Игра тормозит."])) == (
        "Претензии авторов отзывов касаются просадок частоты кадров."
    )
    assert len(requests) == 2
    assert all(request["model"] == "local-test" for request in requests)
    assert all(request["response_format"]["type"] == "json_schema" for request in requests)
    assert all("без обозначения аудитории" in request["messages"][0]["content"] for request in requests)
    assert "The combat" in requests[0]["messages"][1]["content"]
    assert "デッキ" in requests[1]["messages"][1]["content"]
    assert "The combat" not in requests[1]["messages"][1]["content"]


@pytest.mark.parametrize("status,finish,text,match", [
    (503, "stop", "", "HTTP 503"),
    (200, "length", "", "incomplete response"),
    (200, "stop", "The combat is good.", "Russian summary"),
    (200, "stop", "", "empty summary"),
    pytest.param(200, "stop", "В отзывах о видеоигре", "summary length", id="stored-placeholder"),
    pytest.param(200, "stop", "Боевая система увлекает и поощряет эксперименты. " * 10 + "Сюжет медле", "summary length", id="cut-at-501"),
    pytest.param(200, "stop", "Боевая система увлекает и поощряет эксперименты, но обучение оста", "sentence punctuation", id="shorter-cut"),
])
def test_unusable_model_response_is_an_error(monkeypatch, status, finish, text, match):
    client_type = httpx.AsyncClient
    handler = lambda request: httpx.Response(status, json={"choices": [{
        "finish_reason": finish, "message": {"content": json.dumps({"text": text})},
    }]})
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client_type(transport=httpx.MockTransport(handler), **kw))
    with pytest.raises(EnrichmentError, match=match):
        asyncio.run(EnrichmentSource().summarize(["Excellent combat, annoying tutorial."]))


def test_long_reviews_are_summarized_in_full_then_merged(monkeypatch):
    monkeypatch.setenv("ENRICHMENT_LLM_CHUNK_CHARS", "500")
    source = EnrichmentSource()
    paragraph = AsyncMock(return_value="Авторы обсуждают баланс игры и озвучку.")
    monkeypatch.setattr(source._text, "_paragraph", paragraph)
    reviews = [f"Начало {index}. " + "Длинный отзыв о балансе. " * 25 + f"Конец {index}." for index in range(3)]

    assert asyncio.run(source.summarize(reviews)) == paragraph.return_value
    payloads = [call.args[1] for call in paragraph.await_args_list]
    chunks = [payload["материал"] for payload in payloads if "материал" in payload]
    assert len(chunks) > 1 and all(len(chunk) <= 500 for chunk in chunks)
    assert " ".join(" ".join(chunks).split()) == " ".join(" ".join(reviews).split())
    assert "частичные резюме" in payloads[-1]
    assert all("без обозначения аудитории" in call.args[0] for call in paragraph.await_args_list)
    assert all(call.kwargs["review_summary"] for call in paragraph.await_args_list)
    assert "Если в них названа аудитория, опусти её" in paragraph.await_args_list[-1].args[0]


def test_letsplay_checks_ranked_candidates_and_falls_back_to_asr(monkeypatch):
    source = EnrichmentSource()
    unrelated = Video("narrated003", "Another game", {})
    silent = Video("silent00001", "Full run", {})
    narrated = Video("narrated001", "Gameplay comentado", {})
    other = Video("narrated002", "Another narrated video", {})
    search = AsyncMock(return_value=[
        SearchHit(video.id, views, video) for video, views in zip((unrelated, silent, narrated, other), (90, 80, 70, 60))
    ])
    captions = AsyncMock(side_effect=["Vídeo sin voz del autor", ""])
    exclude = AsyncMock(side_effect=[True, False, False])
    verify = AsyncMock(side_effect=[False, True])
    downloaded = []

    async def download(video, directory):
        assert video == narrated
        path = directory / "audio.webm"
        path.write_bytes(b"mock audio")
        downloaded.append(path)
        return path

    async def transcribe(path):
        assert path.is_file()
        return "Estoy tratando de vencer al jefe."

    monkeypatch.setattr(source._youtube, "search", search)
    monkeypatch.setattr(source._youtube, "captions", captions)
    monkeypatch.setattr(source._youtube, "download_audio", download)
    monkeypatch.setattr(source._speech, "check_model", Mock())
    monkeypatch.setattr(source._speech, "transcribe", transcribe)
    monkeypatch.setattr(source._text, "exclude_video", exclude)
    monkeypatch.setattr(source._text, "verify_letsplay", verify)
    monkeypatch.setattr(source._text, "letsplay_summary", AsyncMock(return_value="Автор пытается победить босса."))

    assert asyncio.run(source.letsplay("Example Game")) == {
        "url": narrated.url, "title": narrated.title, "summary": "Автор пытается победить босса.",
        "transcript": "Estoy tratando de vencer al jefe.",
    }
    assert [call.args[0] for call in captions.await_args_list] == [silent, narrated]
    assert all(not path.parent.exists() for path in downloaded)


def test_trailers_and_explicitly_silent_runs_are_skipped_before_caption_lookup(monkeypatch):
    source = EnrichmentSource()
    videos = [
        Video("trailer0001", "Game II — Announcement Trailer — Nintendo Switch 2", {}),
        Video("silent00001", "Game II (No Commentary)", {}),
    ]
    monkeypatch.setattr(source._youtube, "search", AsyncMock(return_value=[
        SearchHit(video.id, 100, video) for video in videos
    ]))
    captions = AsyncMock()
    monkeypatch.setattr(source._youtube, "captions", captions)
    assert asyncio.run(source.letsplay("Game II")) is None
    captions.assert_not_awaited()


def test_dragon_quest_review_with_gameplay_is_skipped_before_model_and_captions(monkeypatch):
    source = EnrichmentSource()
    game = "Dragon Quest Monsters: The Withered World"
    review = Video("ECQNf9WAu_E", f"{game} Review", {"description": "My review with gameplay footage."})
    letsplay = Video("testvideo04", f"{game} — Gameplay Part 1", {})
    monkeypatch.setattr(source._youtube, "search", AsyncMock(return_value=[
        SearchHit(review.id, 1000, review), SearchHit(letsplay.id, 100, letsplay),
    ]))
    exclude = AsyncMock(return_value=False)
    captions = AsyncMock(return_value="I'll try to recruit this monster. It got away, let's try again.")
    monkeypatch.setattr(source._text, "exclude_video", exclude)
    monkeypatch.setattr(source._youtube, "captions", captions)
    monkeypatch.setattr(source._text, "verify_letsplay", AsyncMock(return_value=True))
    monkeypatch.setattr(source._text, "letsplay_summary", AsyncMock(return_value="Ведущий пробует поймать монстра."))

    assert asyncio.run(source.letsplay(game))["url"] == letsplay.url
    exclude.assert_awaited_once_with(game, letsplay)
    captions.assert_awaited_once_with(letsplay)


@pytest.mark.parametrize("game_match,video_format,expected", [
    ("yes", "letsplay", True), ("yes", "review", False), ("no", "letsplay", False), ("unclear", "other", False),
])
def test_letsplay_classification_requires_the_right_game_and_format(monkeypatch, game_match, video_format, expected):
    source = EnrichmentSource()
    ask = AsyncMock(return_value={"game_match": game_match, "video_format": video_format})
    monkeypatch.setattr(source._text, "_ask", ask)
    video = Video("testvideo05", "Game II game footage", {})
    assert asyncio.run(source._text.verify_letsplay("Game II", video, "Commentary")) is expected
    assert set(ask.await_args.args[2]) == {"game_match", "video_format"}


def test_full_game_name_in_narration_corroborates_unpunctuated_video_title(monkeypatch):
    source = EnrichmentSource()
    ask = AsyncMock(return_value={"game_match": "no", "video_format": "letsplay"})
    monkeypatch.setattr(source._text, "_ask", ask)
    game = "Dragon Quest Monsters: The Withered World"
    video = Video("0Z2bnM7paCk", "Dragon Quest Monsters The Withered World Part 1 A NEW WORLD! Gameplay Walkthrough", {})
    assert asyncio.run(source._text.verify_letsplay(game, video, f"Hello and welcome to\n{game}. Let's play."))
    sequel = Video("testvideo06", "Hades II Part 1 Gameplay", {})
    assert not asyncio.run(source._text.verify_letsplay("Hades", sequel, "Welcome to Hades II. Let's play."))


def test_absent_letsplay_is_distinct_from_failed_caption_request(monkeypatch):
    source = EnrichmentSource()
    search = AsyncMock(return_value=[])
    monkeypatch.setattr(source._youtube, "search", search)
    assert asyncio.run(source.letsplay("Unknown game")) is None

    video = Video("testvideo01", "Let's play", {})
    search.return_value = [SearchHit(video.id, 100, video)]
    monkeypatch.setattr(source._text, "exclude_video", AsyncMock(return_value=False))
    monkeypatch.setattr(source._youtube, "captions", AsyncMock(side_effect=EnrichmentError("HTTP 503")))
    with pytest.raises(EnrichmentError, match="503"):
        asyncio.run(source.letsplay("Unknown game"))


def test_missing_asr_model_fails_before_download(monkeypatch):
    monkeypatch.delenv("ENRICHMENT_ASR_MODEL", raising=False)
    source = EnrichmentSource()
    video = Video("testvideo02", "Let's play", {})
    download = AsyncMock()
    monkeypatch.setattr(source._youtube, "search", AsyncMock(return_value=[SearchHit(video.id, 100, video)]))
    monkeypatch.setattr(source._text, "exclude_video", AsyncMock(return_value=False))
    monkeypatch.setattr(source._youtube, "download_audio", download)
    with pytest.raises(EnrichmentError, match="ENRICHMENT_ASR_MODEL"):
        asyncio.run(source.letsplay("Unknown game"))
    download.assert_not_awaited()


def test_candidate_without_view_count_is_skipped(monkeypatch):
    source = EnrichmentSource()
    video = Video("testvideo03", "Let's play", {})
    monkeypatch.setattr(source._youtube, "search", AsyncMock(return_value=[SearchHit(video.id, None, video)]))
    monkeypatch.setattr(source._youtube, "captions", AsyncMock(return_value="I've just reached the next level."))
    monkeypatch.setattr(source._text, "exclude_video", AsyncMock(return_value=False))
    monkeypatch.setattr(source._text, "verify_letsplay", AsyncMock(return_value=True))
    assert asyncio.run(source.letsplay("Example Game")) is None
    source._youtube.captions.assert_not_awaited()
