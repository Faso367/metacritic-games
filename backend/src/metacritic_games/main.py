from contextlib import asynccontextmanager

from fastapi import FastAPI

from .api.routers import catalog, runs
from .bootstrap import Settings, build_api


def create_app(settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.services = build_api(settings or Settings.from_env())
        yield

    app = FastAPI(title="Metacritic Games", lifespan=lifespan)
    app.include_router(catalog.router, prefix="/api")
    app.include_router(runs.router, prefix="/api")
    return app


app = create_app()
