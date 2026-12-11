from sqlite3 import Error

from fastapi import APIRouter, HTTPException

from ..dependencies import CatalogDependency, RunsDependency
from ..schemas.runs import StatusResponse

router = APIRouter()


@router.get("/health")
def health(catalog: CatalogDependency) -> dict[str, str]:
    try:
        catalog.check_health()
    except Error as error:
        raise HTTPException(status_code=503, detail="Database unavailable") from error
    return {"status": "ok"}


@router.get("/status")
def status(runs: RunsDependency) -> StatusResponse:
    return StatusResponse.from_status(runs.status())


@router.post("/runs")
def trigger_run(runs: RunsDependency) -> StatusResponse:
    return StatusResponse.from_status(runs.request())
