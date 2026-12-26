"""Shared documents, the same for every customer portal."""
from fastapi import APIRouter, Depends, HTTPException

from app.core.access import portal_user
from app.core.audit import audit
from app.core.files import file_link
from app.services.portal_docs import my_documents

router = APIRouter(prefix="/my")


@router.get("/documents")
async def documents(user=Depends(portal_user)):
    return await my_documents(user)


@router.post("/documents/{did}/link")
async def link(did: str, user=Depends(portal_user)):
    if not any(d["id"] == did for d in await my_documents(user)):
        raise HTTPException(404, "Document not found")
    await audit(user, "document_link", "documents", did, {"portal": user["role"]})
    return file_link(did, user["id"])
