"""Fake TEI embed server plus llama.cpp reranker as httpx2.MockTransport (importable as `fake_tei` through
`pythonpath`), for core.semantic.TeiClient and everything built on it."""

import asyncio
import json
import math
from collections import defaultdict
from collections.abc import Callable

import httpx2

# Words of one "concept" share a vector, so "apple tree pruning" and "Apfelbaum schneiden" match.
CONCEPTS = {"apple": 0, "apfel": 0, "pruning": 0, "schneiden": 0, "proxy": 1, "nginx": 1, "teig": 2, "bread": 2}


def concept_vector(text: str) -> list[float]:
    vector = [0.0] * 4
    for word, dim in CONCEPTS.items():
        if word in text.lower():
            vector[dim] = 1.0
    if not any(vector):
        vector[3] = 1.0
    norm = math.sqrt(sum(x * x for x in vector))
    return [x / norm for x in vector]


ENDPOINTS = {"/v1/embeddings": "embed", "/v1/rerank": "rerank"}  # any other path answers 404


def count_matches(query: str, text: str) -> float:
    """A rerank score without concepts: a tenth per "match" in the text."""
    return text.count("match") / 10


class FakeTei:
    """TEI 1.9's OpenAI route /v1/embeddings (batch limit 32 -> HTTP 422) plus llama.cpp's /v1/rerank, recording
    every request. A rerank scores each text with `score(query, text)`, by default the similarity of their concept
    vectors."""

    def __init__(self, score: Callable[[str, str], float] | None = None):
        self.requests: list[tuple[str, int]] = []  # (endpoint, number of texts)
        self.bodies: list[dict] = []  # the JSON body of every embed/rerank request
        self.auth: defaultdict[str, list[str | None]] = defaultdict(list)  # endpoint -> Authorization headers
        self.api_keys: dict[str, str] = {}  # endpoint -> key: it answers 401 unless the request carries `Bearer <key>`
        self.active = self.max_active = 0
        self.delay = 0.0
        self.down: set[str] = set()  # endpoints answering 503
        self.reply = None  # if set: the JSON body of every embed/rerank answer (malformed on purpose)
        self.score = score or (lambda query, text: math.sumprod(concept_vector(query), concept_vector(text)))

    async def handler(self, request: httpx2.Request) -> httpx2.Response:
        endpoint = ENDPOINTS.get(request.url.path)
        if endpoint is None:
            return httpx2.Response(404)
        self.auth[endpoint].append(request.headers.get("authorization"))
        body = json.loads(request.content)
        self.bodies.append(body)
        texts = body["input"] if endpoint == "embed" else body["documents"]
        self.requests.append((endpoint, len(texts)))
        self.active += 1
        self.max_active = max(self.max_active, self.active)
        try:
            await asyncio.sleep(self.delay)
        finally:
            self.active -= 1
        if endpoint in self.down:
            return httpx2.Response(503)
        key = self.api_keys.get(endpoint)
        if key and self.auth[endpoint][-1] != f"Bearer {key}":
            return httpx2.Response(401, json={"error": {"message": "Invalid API Key", "type": "authentication_error"}})
        if self.reply is not None:
            return httpx2.Response(200, json=self.reply)
        if endpoint == "embed":
            if len(texts) > 32:
                error = f"batch size {len(texts)} > maximum allowed batch size 32"
                return httpx2.Response(422, json={"error": error, "error_type": "Validation"})
            data = [{"object": "embedding", "embedding": concept_vector(t), "index": i} for i, t in enumerate(texts)]
            return httpx2.Response(200, json={"object": "list", "data": data, "model": "fake/bge-m3"})
        scores = [self.score(body["query"], t) for t in texts]
        order = sorted(range(len(texts)), key=lambda i: -scores[i])
        return httpx2.Response(200, json={"results": [{"index": i, "relevance_score": scores[i]} for i in order]})

    def count(self, endpoint: str) -> int:
        return sum(1 for e, _ in self.requests if e == endpoint)

    @property
    def documents(self) -> list[str]:
        """Every text sent to /v1/rerank, in order."""
        return [text for body in self.bodies if "documents" in body for text in body["documents"]]
