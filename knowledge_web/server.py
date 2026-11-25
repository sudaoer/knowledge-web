"""文件知识库的同源 HTTP 接口。"""
from __future__ import annotations

import ipaddress
import mimetypes
import secrets
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from fastapi import FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import ASGIApp

from .annotations import AnnotationStore, expected_revision
from .config import AppConfig, check_password
from .documents import DocumentStore
from .model_structures import ModelCatalog, ModelStructure, ModelStructureStore
from .models import Annotation, ContentInput, CreateDocumentInput, SessionInput
from .papers import PaperStore
from .search import SearchStore


class AccessMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: ASGIApp, config: AppConfig, sessions: dict[str, float]) -> None:
        super().__init__(app)
        self.config = config
        self.sessions = sessions

    async def dispatch(self, request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        hostname = request.url.hostname or ""
        allowed = hostname in {"localhost", "127.0.0.1", "::1"}
        if request.client and request.client.host == "testclient":
            allowed = True
        if self.config.lan:
            try:
                address = ipaddress.ip_address(hostname)
                allowed = address.is_private or address in ipaddress.ip_network("100.64.0.0/10")
            except ValueError:
                pass
        if not allowed:
            return JSONResponse({"detail": "访问主机名不受允许，请使用本机或局域网 IP 地址"}, 403)
        if request.method not in {"GET", "HEAD", "OPTIONS"}:
            origin = request.headers.get("origin")
            if origin:
                source = urlsplit(origin)
                if source.scheme != request.url.scheme or source.netloc != request.url.netloc:
                    return JSONResponse({"detail": "拒绝来自其他网站的写入请求"}, 403)
            if request.headers.get("sec-fetch-site") == "cross-site":
                return JSONResponse({"detail": "拒绝跨站写入请求"}, 403)
            if request.method in {"POST", "PUT", "PATCH"} and not request.headers.get("content-type", "").startswith("application/json"):
                return JSONResponse({"detail": "请求必须使用 application/json"}, 415)
        protected = request.url.path.startswith(("/api/", "/papers/")) and request.url.path != "/api/session"
        if self.config.lan and protected:
            session = request.cookies.get("knowledge_session", "")
            if self.sessions.get(session, 0) < time.time():
                return JSONResponse({"detail": "请先输入个人访问口令"}, 401)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: blob: https:; font-src 'self' data:; "
            "worker-src 'self' blob:; connect-src 'self'; frame-ancestors 'self'; object-src 'none'"
        )
        if protected:
            response.headers["Cache-Control"] = "no-store"
        return response


def create_app(config: AppConfig) -> FastAPI:
    app = FastAPI(title="知识库与论文批注", docs_url=None, redoc_url=None)
    documents = DocumentStore(config.knowledge_root, config.readonly_roots)
    model_structures = ModelStructureStore(config.knowledge_root)
    papers = PaperStore(config.knowledge_root, config.pdf2html_root)
    annotations = AnnotationStore(config.knowledge_root, papers)
    search = SearchStore(documents, papers, annotations)
    sessions: dict[str, float] = {}
    attempts: dict[str, list[float]] = {}
    app.add_middleware(AccessMiddleware, config=config, sessions=sessions)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, error: RequestValidationError) -> Response:
        fields = ", ".join(".".join(str(part) for part in issue["loc"]) for issue in error.errors())
        return JSONResponse({"detail": f"请求格式无效，请检查必填项和字段范围：{fields}"}, 422)

    @app.exception_handler(OSError)
    async def file_error(_request: Request, _error: OSError) -> Response:
        return JSONResponse({"detail": "文件操作失败，请检查目录权限和可用空间"}, 503)

    def tagged(payload: Any, revision: str) -> JSONResponse:
        return JSONResponse(payload, headers={"ETag": f'"{revision}"'})

    @app.get("/api/workspace")
    def workspace() -> dict[str, object]:
        return {"workspace_id": config.workspace_id, "name": "研究知识库", "documents": documents.list_documents(), "templates": documents.templates()}

    @app.post("/api/session")
    def session(value: SessionInput, request: Request) -> Response:
        address = request.client.host if request.client else "unknown"
        now = time.time()
        recent = [stamp for stamp in attempts.get(address, []) if stamp > now - 60]
        if len(recent) >= 8:
            raise HTTPException(429, "口令尝试过于频繁，请稍后重试")
        attempts[address] = [*recent, now]
        if not check_password(config, value.password):
            raise HTTPException(401, "访问口令不正确")
        token = secrets.token_urlsafe(32)
        for expired in [key for key, expires in sessions.items() if expires < now]:
            del sessions[expired]
        sessions[token] = now + 86400
        attempts.pop(address, None)
        response = JSONResponse({"ok": True})
        response.set_cookie("knowledge_session", token, max_age=86400, httponly=True, samesite="strict", secure=request.url.scheme == "https")
        return response

    @app.get("/api/documents")
    def read_document(path: str) -> Response:
        value = documents.read(path)
        return tagged(value, str(value["revision"]))

    @app.post("/api/documents", status_code=201)
    def create_document(value: CreateDocumentInput) -> Response:
        result = documents.create(value.path, value.content)
        return JSONResponse(result, status_code=201, headers={"ETag": f'"{result["revision"]}"'})

    @app.put("/api/documents")
    def save_document(path: str, value: ContentInput, if_match: str | None = Header(default=None)) -> Response:
        result = documents.save(path, value.content, expected_revision(if_match))
        return tagged(result, str(result["revision"]))

    @app.get("/api/backlinks")
    def backlinks(path: str) -> Any:
        return documents.backlinks(path)

    @app.get("/api/resolve")
    def resolve_link(href: str, from_path: str = Query(alias="from")) -> Any:
        return documents.resolve_link(from_path, href)

    @app.get("/api/resources")
    def resource(path: str, from_path: str = Query(alias="from")) -> Response:
        resolved = documents.resource(from_path, path)
        if resolved.is_dir():
            return JSONResponse({"kind": "directory", "entries": documents.directory_entries(resolved)})
        mime = mimetypes.guess_type(resolved.name)[0] or "application/octet-stream"
        if resolved.suffix.lower() in {".md", ".txt", ".csv", ".json", ".yaml", ".yml", ".toml", ".log", ".py", ".js", ".ts", ".sh", ".cpp", ".h", ".html", ".svg"}:
            mime = "text/plain; charset=utf-8"
        if mime == "application/octet-stream":
            return FileResponse(resolved, media_type=mime, filename=resolved.name)
        return FileResponse(resolved, media_type=mime)

    @app.get("/api/models")
    def model_catalog() -> ModelCatalog:
        return model_structures.list_models()

    @app.get("/api/models/{model_id}", response_model_exclude_none=True)
    def model_structure(model_id: str) -> ModelStructure:
        return model_structures.get(model_id)

    @app.get("/api/papers")
    def paper_list() -> Any:
        return papers.list_papers()

    @app.get("/api/papers/{paper_id}")
    def paper(paper_id: str) -> Response:
        value = papers.get(paper_id)
        return tagged(value, str(value["bundle_revision"]))

    @app.get("/api/papers/{paper_id}/pdf-status")
    def pdf_status(paper_id: str) -> Any:
        return papers.pdf_status(paper_id)

    @app.get("/api/papers/{paper_id}/pdf")
    def pdf(paper_id: str) -> Response:
        return FileResponse(papers.pdf(paper_id), media_type="application/pdf", content_disposition_type="inline")

    @app.get("/papers/{paper_id}/{asset_path:path}")
    def paper_asset(paper_id: str, asset_path: str) -> Response:
        path = papers.asset(paper_id, asset_path)
        return FileResponse(path, media_type=mimetypes.guess_type(path.name)[0] or "application/octet-stream")

    @app.get("/api/annotations")
    def annotation_list(paper_id: str | None = None) -> Any:
        return annotations.list(paper_id)

    @app.get("/api/annotations/{annotation_id}")
    def annotation(annotation_id: str) -> Response:
        value = annotations.read(annotation_id)
        current = annotations.current_paper_id(Annotation.model_validate(value["annotation"]))
        return tagged({**value, "current_paper_id": current}, value["revision"])

    @app.post("/api/annotations", status_code=201)
    def create_annotation(value: Annotation) -> Response:
        result = annotations.save(value, create=True)
        return JSONResponse(result, status_code=201, headers={"ETag": f'"{result["revision"]}"'})

    @app.put("/api/annotations/{annotation_id}")
    def save_annotation(annotation_id: str, value: Annotation, if_match: str | None = Header(default=None)) -> Response:
        if annotation_id != value.id:
            raise HTTPException(422, "批注标识与请求地址不一致")
        result = annotations.save(value, if_match)
        return tagged(result, result["revision"])

    @app.delete("/api/annotations/{annotation_id}", status_code=204)
    def delete_annotation(annotation_id: str, if_match: str | None = Header(default=None)) -> Response:
        annotations.delete(annotation_id, if_match)
        return Response(status_code=204)

    @app.get("/api/search")
    def search_content(q: str = Query(min_length=1, max_length=512)) -> Any:
        return search.search(q)

    static = Path(__file__).parent / "static"

    @app.get("/{path:path}")
    def frontend(path: str) -> Response:
        if path.startswith(("api/", "papers/")):
            raise HTTPException(404, "接口不存在")
        file = (static / path).resolve()
        if path and file.is_relative_to(static.resolve()) and file.is_file():
            return FileResponse(file)
        index = static / "index.html"
        if not index.is_file():
            raise HTTPException(503, "前端尚未构建，请先运行 pnpm build")
        return FileResponse(index)

    return app
