"""Document retrieval for the search_docs tool.

Two backends share one interface:
- PineconeRetriever: a Pinecone integrated index. Pinecone embeds both the records and
  the query with llama-text-embed-v2, so there is no embedding code in this repo.
- LocalRetriever: an in-memory BM25 index over the same chunks. No key or network
  needed; used by tests and as an offline fallback for the demo.
"""

# In plain English: this file finds the most relevant passages in the procedure documents.
# Documents are cut into small pieces ("chunks"); a search returns the best 5 chunks, each with a
# citation saying which file and section it came from.
from __future__ import annotations

import math
import os
import re
from collections import Counter
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from typing import Protocol

from .config import Settings, get_settings

# Which document collections can be searched: HDX procedures, MAS regulations, or both.
SOURCE_SETS = ("procedures", "mas", "all")


# One chunk: a short passage of text plus where it came from.
@dataclass
class Chunk:
    id: str
    source: str
    section: str
    page: int
    text: str
    namespace: str
    score: float = 0.0

    @property
    # The label the AI must quote, e.g. 'withdrawal-holds.md § Release' (or a page number for PDFs).
    def citation(self) -> str:
        where = f"p.{self.page}" if self.page else self.section
        return f"{self.source} § {where}"

    def to_tool_dict(self) -> dict:
        d = asdict(self)
        d["citation"] = self.citation
        d["score"] = round(self.score, 4)
        return d


# ---------------------------------------------------------------------------
# Chunking (shared by ingest and the local backend)
# ---------------------------------------------------------------------------

# Chunk sizes are set in tokens; an English word is about 1.3 tokens, so 500 tokens is about 375 words.
WORDS_PER_TOKEN = 0.75  # rough English average, good enough for sizing chunks


# Cuts a long list of words into overlapping windows. The overlap means a sentence that falls
# on a boundary still appears whole in at least one chunk.
def _windows(words: list[str], size: int, overlap: int) -> list[list[str]]:
    if len(words) <= size:
        return [words]
    step = max(1, size - overlap)
    out = []
    for i in range(0, len(words), step):
        out.append(words[i:i + size])
        if i + size >= len(words):
            break
    return out


# Splits a procedure document at each '## ' heading, then into windows if a section is long.
def chunk_markdown(source: str, text: str, chunk_tokens: int, overlap_tokens: int,
                   namespace: str = "procedures") -> list[Chunk]:
    """Split on `## ` headings, then into ~chunk_tokens windows. Each chunk is prefixed with the
    document title and section heading so it reads on its own and embeds with context."""
    title_m = re.search(r"^# (.+)$", text, re.M)
    title = title_m.group(1).strip() if title_m else source
    parts = re.split(r"^## (.+)$", text, flags=re.M)
    sections: list[tuple[str, str]] = []
    intro = parts[0].replace(f"# {title}", "").strip()
    if intro:
        sections.append(("Overview", intro))
    for i in range(1, len(parts), 2):
        sections.append((parts[i].strip(), parts[i + 1].strip()))

    size = max(50, int(chunk_tokens * WORDS_PER_TOKEN))
    ov = int(overlap_tokens * WORDS_PER_TOKEN)
    chunks: list[Chunk] = []
    for heading, body in sections:
        for w in _windows(body.split(), size, ov):
            n = len(chunks)
            chunks.append(Chunk(id=f"{source}::{n}", source=source, section=heading, page=0,
                                text=f"{title} > {heading}\n{' '.join(w)}", namespace=namespace))
    return chunks


# Splits a PDF page by page, so citations can point to a page number.
def chunk_pdf(path: Path, chunk_tokens: int, overlap_tokens: int, namespace: str = "mas") -> list[Chunk]:
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    size = max(50, int(chunk_tokens * WORDS_PER_TOKEN))
    ov = int(overlap_tokens * WORDS_PER_TOKEN)
    chunks: list[Chunk] = []
    for pno, page in enumerate(reader.pages, start=1):
        words = (page.extract_text() or "").split()
        if not words:
            continue
        for w in _windows(words, size, ov):
            n = len(chunks)
            chunks.append(Chunk(id=f"{path.name}::{n}", source=path.name, section=f"page {pno}", page=pno,
                                text=" ".join(w), namespace=namespace))
    return chunks


# Reads every procedure document (and any MAS PDFs) and returns all the chunks.
def load_corpus(settings: Settings | None = None) -> list[Chunk]:
    s = settings or get_settings()
    r = s.retrieval
    chunks: list[Chunk] = []
    for p in sorted(s.path(s.data.docs_dir).glob("*.md")):
        chunks += chunk_markdown(p.name, p.read_text(encoding="utf-8"), r.chunk_tokens, r.chunk_overlap,
                                 namespace=r.namespaces["procedures"])
    mas_dir = s.path(s.data.mas_dir)
    if mas_dir.exists():
        for p in sorted(mas_dir.glob("*.pdf")):
            chunks += chunk_pdf(p, r.chunk_tokens, r.chunk_overlap, namespace=r.namespaces["mas"])
    return chunks


# ---------------------------------------------------------------------------
# Backends
# ---------------------------------------------------------------------------

# Any search engine used here must offer this one method: search(query, how many, which collection).
class Retriever(Protocol):
    def search(self, query: str, top_k: int, source_set: str = "all") -> list[Chunk]: ...


_TOKEN_RE = re.compile(r"[a-z0-9$]+(?:[-.,][a-z0-9]+)*")


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


# Offline search engine using BM25, a classic keyword-ranking formula: chunks that contain
# the query's rarer words, more often, rank higher. Free, needs no internet, used in tests.
class LocalRetriever:
    """BM25 over the local corpus. Deterministic, free, offline."""

    def __init__(self, chunks: list[Chunk], namespaces: dict[str, str], k1: float = 1.4, b: float = 0.75):
        self.chunks = chunks
        self.namespaces = namespaces
        self.k1, self.b = k1, b
        self.tfs = [Counter(_tokens(c.text)) for c in chunks]
        self.lens = [sum(tf.values()) for tf in self.tfs]
        self.avg = (sum(self.lens) / len(self.lens)) if self.lens else 1.0
        # idf = how rare each word is across all chunks; rare words count for more.
        df: Counter = Counter()
        for tf in self.tfs:
            df.update(tf.keys())
        n = len(chunks)
        self.idf = {t: math.log(1 + (n - d + 0.5) / (d + 0.5)) for t, d in df.items()}

    # Score every chunk against the query and return the best ones.
    def search(self, query: str, top_k: int, source_set: str = "all") -> list[Chunk]:
        wanted = None if source_set == "all" else self.namespaces[source_set]
        q = _tokens(query)
        scored = []
        for i, c in enumerate(self.chunks):
            if wanted and c.namespace != wanted:
                continue
            tf, dl = self.tfs[i], self.lens[i]
            score = 0.0
            for t in q:
                f = tf.get(t, 0)
                if f:
                    score += self.idf[t] * f * (self.k1 + 1) / (f + self.k1 * (1 - self.b + self.b * dl / self.avg))
            if score > 0:
                scored.append((score, c))
        scored.sort(key=lambda x: x[0], reverse=True)
        out = []
        for score, c in scored[:top_k]:
            out.append(Chunk(**{**asdict(c), "score": score}))
        return out


# Cloud search engine. Pinecone turns text into "embeddings" (lists of numbers that capture
# meaning), so it finds passages that mean the same thing even with different words.
# We send plain text; Pinecone does the embedding itself with the llama-text-embed-v2 model.
class PineconeRetriever:
    """Text in, text out: Pinecone embeds the query with the index's hosted model."""

    def __init__(self, settings: Settings | None = None, index=None):
        self.s = settings or get_settings()
        if index is None:
            from pinecone import Pinecone

            api_key = os.environ.get("PINECONE_API_KEY")
            if not api_key:
                raise RuntimeError("PINECONE_API_KEY is not set. Add it to .env, or set retrieval.backend: local.")
            index = Pinecone(api_key=api_key).Index(name=self.s.retrieval.index_name)
        self.index = index

    # Searches one collection (a Pinecone 'namespace') and converts the results into chunks.
    def _search_ns(self, namespace: str, query: str, top_k: int) -> list[Chunk]:
        r = self.s.retrieval
        resp = self.index.search(namespace=namespace, top_k=top_k, inputs={"text": query},
                                 fields=[r.text_field, "source", "section", "page"])
        out = []
        for hit in resp.result.hits:
            f = hit.fields or {}
            out.append(Chunk(id=hit.id, source=f.get("source", "?"), section=f.get("section", ""),
                             page=int(f.get("page", 0) or 0), text=f.get(r.text_field, ""),
                             namespace=namespace, score=float(hit.score)))
        return out

    # Search one or both collections and keep the overall best results.
    def search(self, query: str, top_k: int, source_set: str = "all") -> list[Chunk]:
        ns = self.s.retrieval.namespaces
        targets = list(ns.values()) if source_set == "all" else [ns[source_set]]
        hits: list[Chunk] = []
        for t in targets:
            hits += self._search_ns(t, query, top_k)
        hits.sort(key=lambda c: c.score, reverse=True)
        return hits[:top_k]


@lru_cache(maxsize=1)
# Picks the search engine named in config.yaml (pinecone or local).
def get_retriever() -> Retriever:
    s = get_settings()
    if s.retrieval.backend == "local":
        return LocalRetriever(load_corpus(s), s.retrieval.namespaces)
    return PineconeRetriever(s)


# The function behind the search_docs tool: checks the input, runs the search, returns citations.
def search_docs(query: str, source_set: str | None = "all", *, retriever: Retriever | None = None,
                settings: Settings | None = None) -> dict:
    from .db import ToolInputError

    s = settings or get_settings()
    q = (query or "").strip()
    if not q:
        raise ToolInputError("query must not be empty")
    source_set = source_set or "all"
    if source_set not in SOURCE_SETS:
        raise ToolInputError(f"source_set must be one of {list(SOURCE_SETS)}")
    hits = (retriever or get_retriever()).search(q, s.retrieval.top_k, source_set)
    return {"query": q, "results": [h.to_tool_dict() for h in hits]}
