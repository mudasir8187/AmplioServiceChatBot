from typing import List

from fastapi import APIRouter, UploadFile, HTTPException, Request
import os
import tempfile
import shutil

import config as config
from utils.upload_embed_doc import upload_and_embed_document

router = APIRouter()


def _namespace_from_name(name: str) -> str:
    return "".join(name.strip().lower().split())


def _collect_upload_files(form) -> List[UploadFile]:
    upload_files = [item for item in form.getlist("files") if hasattr(item, "filename")]
    if upload_files:
        return upload_files

    single_file = form.get("file")
    if single_file is not None and hasattr(single_file, "filename"):
        return [single_file]

    return []


def _process_upload_file(
    file: UploadFile,
    kb_namespace: str,
    chunk_size: int,
    chunk_overlap: int,
) -> dict:
    temp_file_path = None
    kb_file_name = file.filename or "upload"

    try:
        with tempfile.NamedTemporaryFile(
            delete=False, suffix=os.path.splitext(kb_file_name)[1]
        ) as temp_file:
            shutil.copyfileobj(file.file, temp_file)
            temp_file_path = temp_file.name

        document_id = upload_and_embed_document(
            user_namespace=kb_namespace,
            file_path=temp_file_path,
            actual_filename=kb_file_name,
            chunk_size=chunk_size,
            chunk_overlap=chunk_overlap,
        )

        if not document_id:
            return {
                "file_name": kb_file_name,
                "status": "failed",
                "error": "Processing failed; check server logs.",
            }

        return {
            "file_name": kb_file_name,
            "document_id": document_id,
            "status": "success",
        }
    except Exception as e:
        return {
            "file_name": kb_file_name,
            "status": "failed",
            "error": str(e),
        }
    finally:
        if temp_file_path and os.path.exists(temp_file_path):
            try:
                os.unlink(temp_file_path)
            except OSError:
                pass
        if hasattr(file, "file") and hasattr(file.file, "close") and not file.file.closed:
            file.file.close()


@router.post("/create_knowledge_base")
async def create_knowledge_base(request: Request):
    """
    Create or extend a knowledge base identified only by `name`.
    Accepts a single file or multiple files in one request.
    Chunk size and overlap use project defaults from config.
    """
    form = await request.form()
    name = form.get("name")
    if not name or not str(name).strip():
        raise HTTPException(status_code=422, detail="Knowledge base name is required.")

    upload_files = _collect_upload_files(form)
    if not upload_files:
        raise HTTPException(status_code=422, detail="At least one file is required.")

    kb_namespace = _namespace_from_name(str(name))
    chunk_size = config.DEFAULT_CHUNK_SIZE
    chunk_overlap = config.DEFAULT_CHUNK_OVERLAP

    results = [
        _process_upload_file(file, kb_namespace, chunk_size, chunk_overlap)
        for file in upload_files
    ]
    uploaded = [r for r in results if r["status"] == "success"]
    failed = [r for r in results if r["status"] == "failed"]

    if not uploaded:
        raise HTTPException(
            status_code=500,
            detail={
                "message": "All files failed to process.",
                "failed": failed,
            },
        )

    file_names = [item["file_name"] for item in uploaded]
    response = {
        "name": str(name).strip(),
        "namespace": kb_namespace,
        "status": "success" if not failed else "partial",
        "uploaded_count": len(uploaded),
        "failed_count": len(failed),
        "uploaded": uploaded,
        "file_names": file_names,
    }
    if failed:
        response["failed"] = failed
    if len(uploaded) == 1:
        response["file_name"] = uploaded[0]["file_name"]

    return response
