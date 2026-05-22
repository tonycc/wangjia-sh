from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from starlette.responses import FileResponse

from app.core.config import Settings, get_settings
from app.core.storage import StoragePathError, normalize_storage_path

router = APIRouter(tags=["storage"])


@router.get("/local-storage/{object_path:path}", include_in_schema=False)
def get_local_storage_object(
    object_path: str,
    settings: Annotated[Settings, Depends(get_settings)],
) -> FileResponse:
    if settings.object_storage_backend != "local":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

    try:
        normalized_path = normalize_storage_path(object_path)
    except StoragePathError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error

    root = Path(settings.object_storage_local_root).resolve()
    target = (root / normalized_path).resolve()

    try:
        target.relative_to(root)
    except ValueError as error:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND) from error

    if not target.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND)

    return FileResponse(target)
