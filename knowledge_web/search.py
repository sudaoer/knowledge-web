"""从 Markdown、论文和批注重建的中英文全文索引。"""
from __future__ import annotations

import hashlib
import re
import sqlite3
import threading
from dataclasses import dataclass
from typing import Any, cast

from .annotations import AnnotationStore, SourceIndex, identity_from_bundle, resolve_paper_id, source_key
from .documents import DocumentStore
from .papers import PaperStore
from .models import Annotation


def tokens(value: str) -> str:
    words = ["e" + item.casefold().replace("-", "").replace("'", "")
             for item in re.findall(r"[A-Za-z0-9]+(?:['-][A-Za-z0-9]+)*", value)]
    for run in re.findall(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]+", value):
        words.extend("u" + character for character in run)
        words.extend("b" + run[index:index + 2] for index in range(len(run) - 1))
    return " ".join(words)


def plain(value: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>|[*_`#>|]", " ", value)).strip()


@dataclass
class SearchEntry:
    key: str
    revision: str
    title: str
    body: str
    result: dict[str, object]


class SearchStore:
    def __init__(self, documents: DocumentStore, papers: PaperStore, annotations: AnnotationStore) -> None:
        self.documents = documents
        self.papers = papers
        self.annotations = annotations
        self.connection = sqlite3.connect(":memory:", check_same_thread=False)
        self.connection.execute("CREATE VIRTUAL TABLE contents USING fts5(key UNINDEXED, title, body)")
        self.entries: dict[str, SearchEntry] = {}
        self.signature = ""
        self.lock = threading.RLock()

    def _collect(self) -> list[SearchEntry]:
        entries: list[SearchEntry] = []
        for item in self.documents.list_documents():
            path = str(item["path"])
            document = self.documents.read(path)
            entries.append(SearchEntry("doc:" + path, str(document["revision"]), str(item["title"]),
                plain(str(document["content"])), {"kind": "document", "path": path}))
        catalog = self.papers.list_papers()
        sources: SourceIndex = {}
        for item in cast(list[dict[str, Any]], catalog["papers"]):
            paper_id = str(item["paper_id"])
            bundle = cast(dict[str, Any], self.papers.get(paper_id))
            identity = identity_from_bundle(bundle)
            sources.setdefault(source_key(identity), []).append((paper_id, identity.sha256))
            revision = str(bundle["bundle_revision"])
            translations = {str(value["id"]): str(value["target"]) for value in bundle["translations"]}
            document = cast(dict[str, Any], bundle["document"])
            title = str(item.get("title_zh") or item["title"])
            entries.append(SearchEntry("paper:" + paper_id, revision, title + " " + str(item["title"]),
                plain(str(document["metadata"].get("abstract", "")) + " " + translations.get("meta.abstract", "")),
                {"kind": "paper", "paper_id": paper_id}))
            for block in cast(list[dict[str, Any]], document["blocks"]):
                block_id = str(block["id"])
                parts = [str(block.get(field, "")) for field in ("source", "caption_source", "footnote_source")]
                parts.extend(translations.get(str(block.get(field, "")), "")
                             for field in ("segment_id", "caption_segment_id", "footnote_segment_id"))
                entries.append(SearchEntry(f"block:{paper_id}:{block_id}", revision, title, plain(" ".join(parts)),
                    {"kind": "paper", "paper_id": paper_id, "block_id": block_id}))
            for note in cast(list[dict[str, Any]], [*document.get("front_matter_notes", []), *document.get("endnotes", [])]):
                note_id = str(note["id"])
                body = " ".join([str(note.get("source", "")), str(note.get("url", "")),
                                 translations.get(str(note.get("segment_id", "")), "")])
                entries.append(SearchEntry(f"block:{paper_id}:{note_id}", revision, title, plain(body),
                    {"kind": "paper", "paper_id": paper_id, "block_id": note_id}))
        for record in self.annotations.list():
            value = record["annotation"]
            current_paper_id = resolve_paper_id(Annotation.model_validate(value), sources)
            body = str(value["body"]) + " " + " ".join(str(target["exact"]) for target in value["targets"])
            entries.append(SearchEntry("annotation:" + str(value["id"]), record["revision"], "论文批注", plain(body),
                {"kind": "annotation", "paper_id": current_paper_id, "annotation_id": value["id"]}))
        return entries

    def search(self, query: str, limit: int = 60) -> list[dict[str, object]]:
        terms = list(dict.fromkeys(tokens(query).split()))
        if not terms:
            return []
        with self.lock:
            entries = self._collect()
            signature = hashlib.sha256("\n".join(f"{item.key}:{item.revision}" for item in entries).encode()).hexdigest()
            if signature != self.signature:
                self.connection.execute("DELETE FROM contents")
                self.connection.executemany("INSERT INTO contents(key,title,body) VALUES(?,?,?)",
                    [(item.key, "" if item.key.startswith("block:") else tokens(item.title), tokens(item.body)) for item in entries])
                self.connection.commit()
                self.entries = {item.key: item for item in entries}
                self.signature = signature
            match = " AND ".join('"' + term + '"' for term in terms)
            rows = self.connection.execute("SELECT key FROM contents WHERE contents MATCH ? ORDER BY bm25(contents,0,5,1) LIMIT ?",
                (match, min(max(limit, 1), 100))).fetchall()
            results: list[dict[str, object]] = []
            for row in rows:
                item = self.entries[str(row[0])]
                position = max(0, item.body.casefold().find(query.casefold()) - 55)
                excerpt = item.body[position:position + 200]
                results.append({**item.result, "title": item.title, "excerpt": ("…" if position else "") + excerpt})
            return results
