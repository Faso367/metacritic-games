from typing import Annotated

from fastapi import APIRouter, HTTPException
from fastapi import Query

from metacritic_games.application.catalog import CatalogSort

from ..dependencies import CatalogDependency
from ..schemas.catalog import GameDetailResponse, GameResponse, GamesResponse

router = APIRouter()


@router.get("/games")
def list_games(
    catalog: CatalogDependency,
    q: str = "",
    platform: str = "",
    sort: CatalogSort = "rating",
    limit: Annotated[int | None, Query(ge=1, le=100)] = None,
) -> GamesResponse:
    entries, platforms = catalog.list_games(q, platform, sort, limit)
    return GamesResponse([GameResponse.from_entry(entry) for entry in entries], platforms)


@router.get("/games/{slug}")
def get_game(slug: str, catalog: CatalogDependency) -> GameDetailResponse:
    result = catalog.get_game(slug)
    if result is None:
        raise HTTPException(status_code=404, detail="Game not found")
    entry, related = result
    return GameDetailResponse.from_entry(entry, related=related)
