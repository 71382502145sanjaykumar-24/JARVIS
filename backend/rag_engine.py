"""
JARVIS Document Intelligence & RAG Engine
Extracts text from PDF, DOCX, TXT, CSV, and code files, splits into chunks,
generates embeddings (OpenAI or deterministic local fallback), and retrieves
relevant passages strictly isolated per user_id.
"""

import csv
import io
import json
import math
import hashlib
import re
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple

from database.db_manager import db
from utils.config import config, sanitize_api_key, validate_api_key
from utils.logger import logger

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".csv", ".md", ".py", ".js", ".html", ".css", ".json", ".sql", ".java", ".c", ".cpp"}
MAX_FILE_BYTES = 10 * 1024 * 1024  # 10 MB


def _cosine_similarity(a: List[float], b: List[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def _local_hash_embedding(text: str, dims: int = 128) -> List[float]:
    """Deterministic feature-hashed bag-of-words embedding for offline/fallback retrieval."""
    vec = [0.0] * dims
    tokens = re.findall(r"[a-zA-Z0-9_]{2,}", text.lower())
    for tok in tokens:
        h = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16)
        idx = h % dims
        vec[idx] += 1.0
    norm = math.sqrt(sum(v * v for v in vec))
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec


def _get_embeddings(texts: List[str]) -> Tuple[List[List[float]], str]:
    """Generates OpenAI embeddings if a valid key is configured, else local hash embeddings."""
    is_valid, _, _ = validate_api_key(config.openai_api_key)
    if is_valid and texts:
        try:
            import openai
            client = openai.OpenAI(api_key=sanitize_api_key(config.openai_api_key))
            resp = client.embeddings.create(model="text-embedding-3-small", input=texts[:64])
            return [item.embedding for item in resp.data], "openai"
        except Exception as e:
            logger.warning(f"OpenAI embedding fallback to local vectors: {e}")

    return [_local_hash_embedding(t) for t in texts], "local_hash"


class RAGEngine:
    """Handles document ingestion, chunking, embedding, and retrieval."""

    def __init__(self, db_manager=None):
        self.db = db_manager or db

    def extract_pages(self, filename: str, file_bytes: bytes) -> List[Tuple[int, str]]:
        """Extracts (page_num, text) pairs from uploaded document bytes."""
        ext = Path(filename).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise ValueError(f"Unsupported file type '{ext}'. Allowed: {', '.join(sorted(ALLOWED_EXTENSIONS))}")
        if len(file_bytes) > MAX_FILE_BYTES:
            raise ValueError("File exceeds maximum allowed size of 10 MB.")

        pages: List[Tuple[int, str]] = []

        if ext == ".pdf":
            from pypdf import PdfReader
            reader = PdfReader(io.BytesIO(file_bytes))
            for idx, page in enumerate(reader.pages, start=1):
                txt = (page.extract_text() or "").strip()
                if txt:
                    pages.append((idx, txt))
        elif ext == ".docx":
            import docx
            doc = docx.Document(io.BytesIO(file_bytes))
            full_text = "\n".join(p.text for p in doc.paragraphs if p.text.strip())
            if full_text:
                pages.append((1, full_text))
        elif ext == ".csv":
            decoded = file_bytes.decode("utf-8", errors="replace")
            reader = csv.reader(io.StringIO(decoded))
            rows = [" | ".join(row) for row in reader if any(cell.strip() for cell in row)]
            if rows:
                pages.append((1, "\n".join(rows)))
        else:
            decoded = file_bytes.decode("utf-8", errors="replace").strip()
            if decoded:
                pages.append((1, decoded))

        return pages

    def chunk_pages(self, pages: List[Tuple[int, str]], chunk_size: int = 800, overlap: int = 120) -> List[Dict[str, Any]]:
        """Splits extracted pages into overlapping chunks while preserving page numbers."""
        chunks: List[Dict[str, Any]] = []
        for page_num, text in pages:
            start = 0
            text_len = len(text)
            while start < text_len:
                end = min(text_len, start + chunk_size)
                piece = text[start:end].strip()
                if piece:
                    chunks.append({"page_num": page_num, "content": piece})
                if end >= text_len:
                    break
                start = max(0, end - overlap)
        return chunks

    def ingest_document(self, user_id: str, filename: str, file_bytes: bytes) -> Dict[str, Any]:
        """Parses, chunks, embeds, and stores a user's document."""
        ext = Path(filename).suffix.lower()
        pages = self.extract_pages(filename, file_bytes)
        if not pages:
            raise ValueError("No readable text could be extracted from this file.")

        chunks = self.chunk_pages(pages)
        embeddings, emb_mode = _get_embeddings([c["content"] for c in chunks])
        for c, emb in zip(chunks, embeddings):
            c["embedding"] = emb

        doc_id = self.db.save_document_chunks(user_id=user_id, filename=filename, file_type=ext, chunks=chunks)
        return {
            "document_id": doc_id,
            "filename": filename,
            "file_type": ext,
            "chunk_count": len(chunks),
            "embedding_mode": emb_mode,
        }

    def retrieve(self, user_id: str, query: str, top_k: int = 4) -> List[Dict[str, Any]]:
        """Retrieves the top_k most relevant chunks belonging strictly to user_id."""
        user_chunks = self.db.get_user_chunks(user_id)
        if not user_chunks or not query.strip():
            return []

        # Use matching embedding dimensionality for query
        first_emb = json.loads(user_chunks[0]["embedding_json"])
        if len(first_emb) == 128:
            query_emb = _local_hash_embedding(query, dims=128)
        else:
            embs, _ = _get_embeddings([query])
            query_emb = embs[0]

        scored: List[Tuple[float, Dict[str, Any]]] = []
        for ch in user_chunks:
            try:
                emb = json.loads(ch["embedding_json"])
                if len(emb) != len(query_emb):
                    # Dimension mismatch fallback to local hash
                    score = _cosine_similarity(_local_hash_embedding(query), _local_hash_embedding(ch["content"]))
                else:
                    score = _cosine_similarity(query_emb, emb)
            except Exception:
                score = 0.0

            # Boost exact keyword overlap slightly
            q_terms = set(re.findall(r"[a-zA-Z0-9_]{3,}", query.lower()))
            c_lower = ch["content"].lower()
            overlap_bonus = sum(0.05 for t in q_terms if t in c_lower)
            scored.append((score + overlap_bonus, ch))

        scored.sort(key=lambda x: x[0], reverse=True)
        results = []
        for score, ch in scored[:top_k]:
            if score > 0.05:
                results.append({
                    "document_id": ch["document_id"],
                    "filename": ch["filename"],
                    "page_num": ch["page_num"],
                    "content": ch["content"],
                    "score": round(score, 4),
                })
        return results


rag_engine = RAGEngine()
