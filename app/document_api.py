from pathlib import Path
import shutil
import json
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, Form, Query, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field

from app import auth
from app.auth import Principal, current_user, require_admin
from app.config import ROOT
from app.errors import ApiError, invalid
from app.documents import Documents, SUPPORTED, VisibilityConflict
from app.storage import total_count, visible

router = APIRouter(prefix="/v1/documents", tags=["documents"])
documents = Documents()
MAX_UPLOAD_BYTES = 50 * 1024 * 1024


class DocumentView(BaseModel):
    id: str
    name: str
    status: str
    visibility: str
    error_message: str | None = None
    sha256: str | None = None
    source_format: str | None = None
    media_type: str | None = None
    size_bytes: int | None = None
    page_count: int | None = None
    markdown_page_count: int | None = None
    metadata: dict = Field(default_factory=dict)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class DocumentPage(BaseModel):
    page_index: int
    source_page: int | None
    markdown: str


class MediaAsset(BaseModel):
    id: str
    source_page: int | None
    caption: str
    caption_model: str
    sha256: str


class Confirmation(BaseModel):
    confirmation_id: str


class DocumentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    visibility: Literal["public", "private"]


def view(row: dict) -> DocumentView:
    return DocumentView(**row)


def readable(document_id: str, user: Principal) -> dict:
    """Return a document the user may read. Private documents look missing to other roles."""
    row = documents.get(document_id)
    if row and row["visibility"] not in visible(user.is_admin):
        auth.record_denied(user, "document.read", document_id)
        row = None
    if not row:
        raise ApiError("RESOURCE_NOT_FOUND", "Không tìm thấy tài liệu.")
    return row


@router.post("", response_model=DocumentView, status_code=202)
async def upload(background: BackgroundTasks, file: UploadFile = File(...),
                 ocr: bool = Form(False), language: str = Form("vi"), engine: str = Form("rapid"),
                 metadata: str = Form("{}"), caption_images: bool = Form(False),
                 visibility: Literal["public", "private"] = Form(...), user: Principal = Depends(require_admin)):
    name = Path(file.filename or "").name
    if Path(name).suffix.lower() not in SUPPORTED:
        raise ApiError("UNSUPPORTED_MEDIA_TYPE")
    if not language.isalpha() or len(language) != 2:
        raise invalid("language", "Mã ngôn ngữ OCR phải có hai chữ cái.")
    if engine not in ("rapid", "easy"):
        raise invalid("engine", "OCR engine phải là rapid hoặc easy.")
    try:
        parsed_metadata = json.loads(metadata)
        json.dumps(parsed_metadata, allow_nan=False)
    except ValueError:
        raise invalid("metadata", "Metadata phải là JSON hợp lệ.")
    if not isinstance(parsed_metadata, dict):
        raise invalid("metadata", "Metadata phải là JSON object.")
    data = bytearray()
    while part := await file.read(1024 * 1024):
        data.extend(part)
        if len(data) > MAX_UPLOAD_BYTES:
            raise ApiError("UPLOAD_TOO_LARGE")
    if not data:
        raise invalid("file", "Tệp rỗng.")
    try:
        row, created = documents.register(name, bytes(data), ocr, language.lower(), engine, parsed_metadata,
                                          caption_images, visibility=visibility, actor=user)
    except VisibilityConflict:
        raise ApiError("VISIBILITY_CONFLICT")
    if created:
        background.add_task(documents.process, row["id"])
    return view(row)


@router.get("", response_model=list[DocumentView])
def list_documents(response: Response, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                   visibility: Literal["public", "private"] | None = None, user: Principal = Depends(current_user)):
    allowed = [item for item in visible(user.is_admin) if visibility in (None, item)]
    rows = documents.list(limit, offset, allowed)
    response.headers["X-Total-Count"] = str(total_count(rows, offset, lambda: documents.list(1, 0, allowed)))
    return [view(row) for row in rows]


@router.get("/{document_id}", response_model=DocumentView)
def get_document(document_id: str, user: Principal = Depends(current_user)):
    return view(readable(document_id, user))


@router.get("/{document_id}/pages", response_model=list[DocumentPage])
def get_pages(document_id: str, limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0),
              user: Principal = Depends(current_user)):
    readable(document_id, user)
    return documents.pages(document_id, limit, offset)


@router.get("/{document_id}/original")
def get_original(document_id: str, user: Principal = Depends(current_user)):
    row = readable(document_id, user)
    if not row["original_path"] or not (ROOT / row["original_path"]).is_file():
        raise ApiError("RESOURCE_NOT_FOUND", "Không tìm thấy bản gốc.")
    return FileResponse(ROOT / row["original_path"], media_type=row["media_type"], filename=row["name"])


@router.get("/{document_id}/assets", response_model=list[MediaAsset])
def get_assets(document_id: str, user: Principal = Depends(current_user)):
    readable(document_id, user)
    return documents.assets(document_id)


@router.get("/{document_id}/assets/{asset_id}")
def get_asset(document_id: str, asset_id: str, user: Principal = Depends(current_user)):
    readable(document_id, user)
    for asset in documents.assets(document_id):
        if asset["id"] == asset_id and (ROOT / asset["asset_path"]).is_file():
            return FileResponse(ROOT / asset["asset_path"], media_type="image/png")
    raise ApiError("RESOURCE_NOT_FOUND", "Không tìm thấy ảnh.")


@router.post("/{document_id}/retry", response_model=DocumentView, status_code=202)
def retry(document_id: str, background: BackgroundTasks, user: Principal = Depends(require_admin)):
    if not documents.get(document_id):
        raise ApiError("RESOURCE_NOT_FOUND", "Không tìm thấy tài liệu.")
    if not documents.retry(document_id):
        raise ApiError("DOCUMENT_NOT_RETRYABLE")
    background.add_task(documents.process, document_id)
    return view(documents.get(document_id))


@router.delete("/{document_id}")
def delete(document_id: str, confirm: bool = False, user: Principal = Depends(require_admin)):
    if not documents.get(document_id):
        raise ApiError("RESOURCE_NOT_FOUND", "Không tìm thấy tài liệu.")
    raise ApiError("DELETE_CONFIRMATION_REQUIRED")


@router.post("/{document_id}/delete-requests", status_code=202)
def request_delete(document_id: str, user: Principal = Depends(require_admin)):
    if not documents.get(document_id):
        raise ApiError("RESOURCE_NOT_FOUND", "Không tìm thấy tài liệu.")
    result = documents.request_delete(document_id, user)
    if not result:
        raise ApiError("DOCUMENT_PROCESSING")
    return {"confirmation_id": result["id"], "document_id": document_id, "expires_at": result["expires_at"]}


@router.post("/{document_id}/delete-confirmations")
def confirm_delete(document_id: str, request: Confirmation, user: Principal = Depends(require_admin)):
    removed = documents.confirm_delete(document_id, request.confirmation_id, user)
    if not removed:
        raise ApiError("DELETE_CONFIRMATION_INVALID")
    if removed["original_path"]:
        (ROOT / removed["original_path"]).unlink(missing_ok=True)
        try:
            UUID(document_id)
        except ValueError:
            pass
        else:
            shutil.rmtree(ROOT / "data/processed" / document_id, ignore_errors=True)
            shutil.rmtree(ROOT / "data/assets" / document_id, ignore_errors=True)
    return {"status": "deleted", "id": document_id}


@router.patch("/{document_id}", response_model=DocumentView)
def update_document(document_id: str, body: DocumentUpdate, user: Principal = Depends(require_admin)):
    row = readable(document_id, user)
    if body.visibility == "private":
        row = documents.make_private(document_id, user)
        if not row:
            raise ApiError("RESOURCE_NOT_FOUND", "Không tìm thấy tài liệu.")
    elif row["visibility"] != "public":
        raise ApiError("PUBLISH_CONFIRMATION_REQUIRED")
    return view(row)


@router.post("/{document_id}/publish-requests", status_code=202)
def request_publish(document_id: str, user: Principal = Depends(require_admin)):
    readable(document_id, user)
    result = documents.request_publish(document_id, user)
    if not result:
        raise ApiError("DOCUMENT_ALREADY_PUBLIC")
    return {"confirmation_id": result["id"], "document_id": document_id, "expires_at": result["expires_at"]}


@router.post("/{document_id}/publish-confirmations", response_model=DocumentView)
def confirm_publish(document_id: str, request: Confirmation, user: Principal = Depends(require_admin)):
    row = documents.confirm_publish(document_id, request.confirmation_id, user)
    if not row:
        raise ApiError("PUBLISH_CONFIRMATION_INVALID")
    return view(row)
