"""Verification documents (blueprint §8.1 step 3). Files live in the private
'partner-documents' Storage bucket; only the backend reads or writes them."""

import re
from uuid import UUID, uuid4

from app.core import audit
from app.core.db import UnitOfWork
from app.core.errors import Conflict, Forbidden, NotFound, Unprocessable
from app.core.permissions import require_permission
from app.core.runtime import runtime
from app.core.scanner import InfectedFile, scan
from app.core.supabase_admin import storage_delete, storage_signed_url, storage_upload
from app.modules.partners import queries
from app.modules.partners.access import Membership, require_profile_manager
from app.modules.partners.schemas import Document, DocumentReview, DownloadLink

BUCKET = "partner-documents"
MAX_BYTES = 10 * 1024 * 1024
MAX_DOCUMENTS = 50
SIGNED_URL_SECONDS = 300

# Content type is decided from the file's bytes, not the client's claim.
_SIGNATURES: tuple[tuple[bytes, str], ...] = (
    (b"%PDF-", "application/pdf"),
    (b"\x89PNG\r\n\x1a\n", "image/png"),
    (b"\xff\xd8\xff", "image/jpeg"),
)


def sniff_content_type(data: bytes) -> str:
    for signature, content_type in _SIGNATURES:
        if data.startswith(signature):
            return content_type
    raise Unprocessable("Upload a PDF, PNG or JPEG file")


def safe_file_name(name: str | None) -> str:
    base = (name or "document").rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", base).strip("._") or "document"
    return cleaned[:100]


async def upload(uow: UnitOfWork, m: Membership, *, doc_type: str, file_name: str | None, data: bytes) -> Document:
    await require_profile_manager(uow, m)
    if not data:
        raise Unprocessable("The file is empty")
    if len(data) > MAX_BYTES:
        raise Unprocessable("Files must be 10 MB or smaller")
    content_type = sniff_content_type(data)
    async with uow.system():
        count = (await uow.execute("select count(*) from public.partner_documents where partner_id = :id",
                                   {"id": m.partner_id})).scalar_one()
    if count >= MAX_DOCUMENTS:
        raise Conflict("Document limit reached; contact support")
    result = await scan(data)
    if not result.clean:
        # Recorded in its own transaction: the request itself fails and rolls back.
        async with runtime().db.unit_of_work(uow.principal) as own:
            await audit.record(own, action="partner.document_malware_blocked", resource_type="partner",
                               resource_id=m.partner_id, tenant_id=m.tenant_id,
                               metadata={"file_name": safe_file_name(file_name), "signature": result.signature,
                                         "engine": result.engine, "size_bytes": len(data)})
        raise InfectedFile("The file contains malware and was not stored. Upload a clean copy.")

    doc_id = uuid4()
    name = safe_file_name(file_name)
    path = f"{m.partner_id}/{doc_id}/{name}"
    await storage_upload(BUCKET, path, data, content_type)
    try:
        async with uow.system():
            await uow.execute(
                """insert into public.partner_documents
                     (id, partner_id, doc_type, storage_path, file_name, content_type, size_bytes, uploaded_by,
                      scan_status, scan_engine, scanned_at)
                   values (:id, :pid, :t, :path, :name, :ct, :size, :by, :scan, :engine,
                           case when :scan = 'clean' then now() end)""",
                {"id": doc_id, "pid": m.partner_id, "t": doc_type, "path": path, "name": name, "ct": content_type,
                 "size": len(data), "by": m.user_id, "scan": "clean" if result.scanned else "not_scanned",
                 "engine": result.engine})
            doc = next(d for d in await queries.documents(uow, m.partner_id) if d.id == doc_id)
        await audit.record(uow, action="partner.document_uploaded", resource_type="partner", resource_id=m.partner_id,
                           tenant_id=m.tenant_id, after={"document_id": str(doc_id), "doc_type": doc_type,
                                                         "size_bytes": len(data)})
    except Exception:
        await storage_delete(BUCKET, path)
        raise
    return doc


async def review(uow: UnitOfWork, partner_id: UUID, document_id: UUID, data: DocumentReview) -> Document:
    await require_permission(uow, "partners.manage")
    assert uow.principal is not None
    if data.status == "rejected" and not (data.note or "").strip():
        raise Unprocessable("Say why the document is rejected")
    async with uow.system():
        partner = await queries.partner_row(uow, partner_id)
        updated = (await uow.execute(
            """update public.partner_documents
                  set status = cast(:s as public.document_review_status), review_note = :n, reviewed_by = :by,
                      reviewed_at = now()
                where id = :id and partner_id = :pid returning id""",
            {"s": data.status, "n": data.note, "by": uow.principal.user_id, "id": document_id,
             "pid": partner_id})).first()
        if updated is None:
            raise NotFound("Document not found")
        doc = next(d for d in await queries.documents(uow, partner_id) if d.id == document_id)
    await audit.record(uow, action=f"partner.document_{data.status}", resource_type="partner", resource_id=partner_id,
                       tenant_id=partner.tenant_id, after={"document_id": str(document_id), "note": data.note})
    return doc


async def download_link(uow: UnitOfWork, partner_id: UUID, document_id: UUID, *,
                        as_member: Membership | None) -> DownloadLink:
    if as_member is None:
        await require_permission(uow, "partners.read")
    elif as_member.partner_id != partner_id:
        raise Forbidden()
    async with uow.system():
        row = (await uow.execute(
            "select storage_path, file_name from public.partner_documents where id = :id and partner_id = :pid",
            {"id": document_id, "pid": partner_id})).first()
    if row is None:
        raise NotFound("Document not found")
    url = await storage_signed_url(BUCKET, row.storage_path, expires_in=SIGNED_URL_SECONDS, download_name=row.file_name)
    return DownloadLink(url=url, expires_in=SIGNED_URL_SECONDS)
