"""Fake LightRAG 1.5.7 as httpx2.MockTransport (importable as `fake_lightrag` through `pythonpath`): the shapes
of /query/data, /query, /documents/paginated and /openapi.json as measured on 2026-10-12, with invented content
(no excerpts from the user's books)."""

import asyncio
import copy
import json
from typing import Any

import httpx2

from knowledge_proxy.core.drift import load_lock
from knowledge_proxy.sources.lightrag import LOCK_PATH

NOVEL, RULES = "Glass Tower (novel).md", "Glass Tower - Rules.md"


def data_reply() -> dict[str, Any]:
    return {
        "status": "success",
        "message": "Query processed successfully",
        "data": {
            "entities": [
                {
                    "entity_name": "Mira Holt",
                    "entity_type": "person",
                    "description": "Mira Holt is a tall archivist with grey eyes.<SEP>She wears a green coat.",
                    "source_id": "chunk-1<SEP>chunk-2",
                    "file_path": f"{NOVEL}<SEP>{RULES}",
                    "created_at": 1791455289,
                },
                {
                    "entity_name": "Glass Tower",
                    "entity_type": "location",
                    "description": "A tower of green glass at the edge of the moor.",
                    "source_id": "chunk-2",
                    "file_path": NOVEL,
                    "created_at": 1791368889,  # a day before the others
                },
            ],
            "relationships": [
                {
                    "src_id": "Mira Holt",
                    "tgt_id": "Glass Tower",
                    "description": "Mira Holt guards the Glass Tower.",
                    "keywords": "Wache,Ort",
                    "weight": 2.0,
                    "source_id": "chunk-2",
                    "file_path": NOVEL,
                    "created_at": 1791455290,
                }
            ],
            "chunks": [
                {
                    "reference_id": "1",
                    "content": "### 3. The archive\n\nMira Holt pushed the heavy door open.",
                    "file_path": NOVEL,
                    "chunk_id": "chunk-1",
                },
                {
                    "reference_id": "2",
                    "content": "Rule 12: an archivist may carry one lantern.",
                    "file_path": RULES,
                    "chunk_id": "chunk-2",
                },
            ],
            "references": [{"reference_id": "1", "file_path": NOVEL}, {"reference_id": "2", "file_path": RULES}],
        },
        "metadata": {"query_mode": "mix", "keywords": {"high_level": ["Aussehen"], "low_level": ["Mira Holt"]}},
    }


def ask_reply() -> dict[str, Any]:
    return {
        "response": "Mira Holt is tall, has grey eyes and wears a green coat.",
        "references": [
            {"reference_id": "1", "file_path": NOVEL, "content": None},
            {"reference_id": "2", "file_path": RULES, "content": None},
        ],
        "response_time": 39.01,
        "llm_generated": True,
    }


def document(file_path: str, **overrides: Any) -> dict[str, Any]:
    return {
        "id": "doc-" + file_path.split()[0].lower(),
        "content_summary": f"# {file_path[:-3]}\n\nA. N. Author\n\nHamburg 2014...",
        "content_length": 433543,
        "status": "processed",
        "created_at": "2026-10-07T20:16:29.505126+00:00",
        "updated_at": "2026-10-08T10:37:24.854978+00:00",
        "track_id": "upload_20261007_201629_e1020d38",
        "chunks_count": 82,
        "error_msg": None,
        "metadata": {"source_file": file_path},
        "file_path": file_path,
        **overrides,
    }


def documents_reply(docs: list[dict[str, Any]] | None = None, has_next: bool = False) -> dict[str, Any]:
    docs = [document(NOVEL), document(RULES)] if docs is None else docs
    return {
        "documents": docs,
        "pagination": {"page": 1, "page_size": 200, "total_count": len(docs), "has_next": has_next},
        "status_counts": {"processed": len(docs), "all": len(docs)},
    }


def openapi() -> dict[str, Any]:
    """The used part of LightRAG's OpenAPI document (shape of api version 0344, schemas shortened)."""

    def body(name: str) -> dict[str, Any]:
        return {"content": {"application/json": {"schema": {"$ref": f"#/components/schemas/{name}"}}}}

    return {
        "openapi": "3.1.0",
        "info": {"title": "LightRAG Server API", "version": "0344"},
        "paths": {
            "/query": {"post": {"requestBody": body("QueryRequest"), "responses": {"200": body("QueryResponse")}}},
            "/query/data": {
                "post": {
                    "requestBody": body("QueryRequest"),
                    "responses": {
                        "200": {
                            "content": {
                                "application/json": {
                                    "schema": {
                                        "$ref": "#/components/schemas/QueryDataResponse",
                                        "properties": {"status": {"type": "string", "enum": ["success", "failure"]}},
                                    }
                                }
                            }
                        }
                    },
                }
            },
            "/documents/paginated": {
                "post": {"requestBody": body("DocumentsRequest"), "responses": {"200": body("PaginatedDocsResponse")}}
            },
            "/documents/upload": {"post": {"responses": {"200": body("InsertResponse")}}},
        },
        "components": {
            "schemas": {
                "QueryRequest": {
                    "type": "object",
                    "required": ["query"],
                    "properties": {
                        "query": {"type": "string"},
                        "mode": {"type": "string", "enum": ["local", "global", "hybrid", "naive", "mix", "bypass"]},
                        "max_total_tokens": {"anyOf": [{"type": "integer"}, {"type": "null"}]},
                    },
                },
                "QueryResponse": {"type": "object", "properties": {"response": {"type": "string"}}},
                "QueryDataResponse": {"type": "object", "properties": {"data": {"type": "object"}}},
                "DocumentsRequest": {"type": "object", "properties": {"page_size": {"type": "integer"}}},
                "PaginatedDocsResponse": {
                    "type": "object",
                    "properties": {
                        "documents": {"type": "array", "items": {"$ref": "#/components/schemas/DocStatusResponse"}}
                    },
                },
                "DocStatusResponse": {
                    "type": "object",
                    "properties": {
                        "status": {"$ref": "#/components/schemas/DocStatus"},
                        "file_path": {"type": "string"},
                    },
                },
                "DocStatus": {"type": "string", "enum": ["pending", "processing", "processed", "failed"]},
                "InsertResponse": {"type": "object"},
            }
        },
    }


# The request fields per operation ("POST /query") of the shipped contract lock, $refs resolved there.
FIELDS = {op: set(tool["request"]["properties"]) for op, tool in load_lock(LOCK_PATH)["tools"].items()}

ROUTES = {
    ("POST", "/query/data"): lambda fake: fake.data,
    ("POST", "/query"): lambda fake: fake.ask,
    ("POST", "/documents/paginated"): lambda fake: fake.documents,
    ("GET", "/openapi.json"): lambda fake: fake.openapi,
}


class FakeLightRag:
    """Answers like LightRAG 1.5.7 and records every request. Change `data`, `ask`, `documents` or `openapi` to
    answer differently; `workspaces` (name -> documents reply) answers /documents/paginated for a
    LIGHTRAG-WORKSPACE header, any other workspace gets `documents` (the header is ignored, as in the probe of
    2026-10-13). Like LightRAG, /query/data in mode naive answers passages only: no entities, no relationships.
    `status` (path -> HTTP status), `raw` (path -> body bytes), `error` (raised by the transport) and `delay`
    (seconds) simulate failures. Stricter than LightRAG, which ignores unknown body fields: a field the contract
    lock does not know is refused with HTTP 422, so a misspelled field name fails the test."""

    def __init__(self):
        self.requests: list[httpx2.Request] = []
        self.bodies: list[dict[str, Any]] = []
        self.data, self.ask, self.documents, self.openapi = data_reply(), ask_reply(), documents_reply(), openapi()
        self.workspaces: dict[str, dict[str, Any]] = {}
        self.status: dict[str, int] = {}
        self.raw: dict[str, bytes] = {}
        self.error: Exception | None = None
        self.delay = 0.0

    async def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        await asyncio.sleep(self.delay)
        path = request.url.path
        if request.content:
            body = json.loads(request.content)
            self.bodies.append(body)
            unknown = sorted(set(body) - FIELDS.get(f"{request.method} {path}", set(body)))
            if unknown:
                detail = [
                    {"type": "extra_forbidden", "loc": ["body", key], "msg": "Extra inputs are not permitted"}
                    for key in unknown
                ]
                return httpx2.Response(422, json={"detail": detail})
        if path in self.status:
            detail = {"detail": "internal detail at http://10.0.0.5/secret"}
            return httpx2.Response(self.status[path], json=detail)
        if path in self.raw:
            return httpx2.Response(200, content=self.raw[path])
        workspace = request.headers.get("lightrag-workspace")
        if path == "/documents/paginated" and workspace in self.workspaces:
            return httpx2.Response(200, json=copy.deepcopy(self.workspaces[workspace]))
        route = ROUTES.get((request.method, path))
        if route is None:
            return httpx2.Response(404, json={"detail": "Not Found"})
        reply = copy.deepcopy(route(self))
        if (request.method, path) == ("POST", "/query/data") and self.bodies[-1].get("mode") == "naive":
            data = reply.get("data")
            if isinstance(data, dict):  # naive searches the passages, not the knowledge graph
                data["entities"], data["relationships"] = [], []
        return httpx2.Response(200, json=reply)

    def transport(self) -> httpx2.MockTransport:
        return httpx2.MockTransport(self.handler)
