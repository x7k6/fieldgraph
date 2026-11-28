"""The shared v1 wire format. Preserve additional metadata returned by the index."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class IndexRecord(BaseModel):
    model_config = ConfigDict(extra="allow")


class Health(BaseModel):
    status: Literal["ok"]
    version: str


class Counts(IndexRecord):
    documents: int
    chunks: int
    nodes: int
    edges: int
    errors: int


class Watch(IndexRecord):
    enabled: bool
    interval_seconds: float


class Activity(IndexRecord):
    path: str
    status: str
    timestamp: str | float


class Status(IndexRecord):
    counts: Counts
    watch: Watch
    activity: list[Activity]


class Citation(IndexRecord):
    document_id: str
    path: str
    chunk_id: str | int
    text: str
    line_start: int = Field(ge=1)
    line_end: int = Field(ge=1)
    page: int | None = Field(ge=1)


class Document(IndexRecord):
    id: str
    path: str
    title: str
    kind: str
    status: Literal["indexed", "empty", "error"]
    chunk_count: int


class DocumentDetail(Document):
    citations: list[Citation]
    citations_offset: int
    citations_limit: int
    citations_truncated: bool


class DocumentList(IndexRecord):
    documents: list[Document]
    total: int


class ScanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = Field(default=".", min_length=1, max_length=4096, description="Vault-relative folder.")


class ScanError(IndexRecord):
    path: str
    message: str


class ScanResult(IndexRecord):
    indexed: int
    unchanged: int
    removed: int
    errors: list[ScanError]


class Node(IndexRecord):
    id: str
    label: str
    type: Literal["entity", "document"]


class Edge(IndexRecord):
    source: str
    target: str
    type: str
    weight: int | float


class Graph(IndexRecord):
    nodes: list[Node]
    edges: list[Edge]


class Neighborhood(Graph):
    node: Node
    documents: list[Document]
    citations: list[Citation]


class SearchResult(IndexRecord):
    query: str
    answer: str
    citations: list[Citation]
