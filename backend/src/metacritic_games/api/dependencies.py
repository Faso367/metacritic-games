from typing import Annotated

from fastapi import Depends, Request

from metacritic_games.application.catalog import Catalog
from metacritic_games.application.runs import Runs


def catalog(request: Request) -> Catalog:
    return request.app.state.services.catalog


def runs(request: Request) -> Runs:
    return request.app.state.services.runs


CatalogDependency = Annotated[Catalog, Depends(catalog)]
RunsDependency = Annotated[Runs, Depends(runs)]
