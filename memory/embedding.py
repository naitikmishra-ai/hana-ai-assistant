"""
embedding.py — Semantic vector operations for the memory system.

Uses sentence-transformers (all-MiniLM-L6-v2) for lightweight, fast embeddings.
Maintains an in-memory FAISS-like index using numpy for similarity search.

The model is loaded lazily on first use and cached for the session lifetime.
"""

import threading
import logging
import struct
import numpy as np
from functools import lru_cache

from memory.config import EMBEDDING_MODEL, EMBEDDING_DIM, EMBEDDING_BATCH_SIZE

_logger = logging.getLogger("hana.memory")

# ── Model singleton ─────────────────────────────────────────────────────

_model = None
_model_lock = threading.Lock()


def _get_model():
    """Lazy-load the sentence-transformer model (thread-safe singleton)."""
    global _model
    if _model is None:
        with _model_lock:
            if _model is None:
                _logger.info(f"Loading embedding model: {EMBEDDING_MODEL}")
                from sentence_transformers import SentenceTransformer
                _model = SentenceTransformer(EMBEDDING_MODEL)
                _logger.info("Embedding model loaded")
    return _model


# ── Core embedding functions ────────────────────────────────────────────

def encode_text(text: str) -> np.ndarray:
    """Encode a single text into a normalized embedding vector.
    
    Returns:
        numpy array of shape (EMBEDDING_DIM,), L2-normalized.
    """
    model = _get_model()
    vec = model.encode(text, normalize_embeddings=True, show_progress_bar=False)
    return vec.astype(np.float32)


def encode_batch(texts: list) -> np.ndarray:
    """Encode multiple texts into normalized embedding vectors.
    
    Returns:
        numpy array of shape (len(texts), EMBEDDING_DIM).
    """
    if not texts:
        return np.empty((0, EMBEDDING_DIM), dtype=np.float32)

    model = _get_model()
    vecs = model.encode(
        texts,
        normalize_embeddings=True,
        show_progress_bar=False,
        batch_size=EMBEDDING_BATCH_SIZE,
    )
    return vecs.astype(np.float32)


# ── Serialization (numpy ↔ SQLite BLOB) ─────────────────────────────────

def embedding_to_bytes(vec: np.ndarray) -> bytes:
    """Serialize a numpy embedding to bytes for SQLite storage."""
    return vec.astype(np.float32).tobytes()


def bytes_to_embedding(data: bytes) -> np.ndarray:
    """Deserialize bytes from SQLite back to numpy embedding."""
    return np.frombuffer(data, dtype=np.float32).copy()


# ── Similarity computation ──────────────────────────────────────────────

def cosine_similarity(vec_a: np.ndarray, vec_b: np.ndarray) -> float:
    """Compute cosine similarity between two normalized vectors.
    
    Since our embeddings are already L2-normalized, this is just dot product.
    """
    return float(np.dot(vec_a, vec_b))


def batch_cosine_similarity(query_vec: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    """Compute cosine similarity between a query vector and a matrix of vectors.
    
    Args:
        query_vec: shape (EMBEDDING_DIM,)
        matrix:    shape (N, EMBEDDING_DIM)
    
    Returns:
        numpy array of shape (N,) with similarity scores.
    """
    if matrix.shape[0] == 0:
        return np.array([], dtype=np.float32)
    # Both are L2-normalized, so similarity = dot product
    return matrix @ query_vec


# ── In-memory index ────────────────────────────────────────────────────

class EmbeddingIndex:
    """Lightweight in-memory vector index backed by numpy.
    
    Supports:
      - Adding vectors with associated memory IDs
      - Top-K similarity search
      - Rebuilding from storage
    
    Uses brute-force search (fine for <10K memories, which covers
    personal assistant use cases). For scale, swap in FAISS.
    """

    def __init__(self):
        self._ids = []           # memory_id list, aligned with rows of _matrix
        self._matrix = None      # (N, EMBEDDING_DIM) numpy array
        self._lock = threading.Lock()

    def add(self, mem_id: int, vec: np.ndarray):
        """Add a single vector to the index."""
        with self._lock:
            self._ids.append(mem_id)
            row = vec.reshape(1, -1).astype(np.float32)
            if self._matrix is None:
                self._matrix = row
            else:
                self._matrix = np.vstack([self._matrix, row])

    def remove(self, mem_id: int):
        """Remove a vector by memory ID."""
        with self._lock:
            if mem_id in self._ids:
                idx = self._ids.index(mem_id)
                self._ids.pop(idx)
                if self._matrix is not None and self._matrix.shape[0] > 0:
                    self._matrix = np.delete(self._matrix, idx, axis=0)
                    if self._matrix.shape[0] == 0:
                        self._matrix = None

    def search(self, query_vec: np.ndarray, top_k: int = 5, threshold: float = 0.0):
        """Find the top-K most similar memory IDs.
        
        Args:
            query_vec: normalized embedding of the query
            top_k:     max results to return
            threshold: minimum similarity to include
        
        Returns:
            list of (memory_id, similarity_score) tuples, descending by score.
        """
        with self._lock:
            if self._matrix is None or self._matrix.shape[0] == 0:
                return []

            scores = batch_cosine_similarity(query_vec, self._matrix)
            
            # Filter by threshold
            mask = scores >= threshold
            valid_indices = np.where(mask)[0]
            
            if len(valid_indices) == 0:
                return []

            # Get top-K indices among valid ones
            valid_scores = scores[valid_indices]
            top_indices = np.argsort(valid_scores)[::-1][:top_k]

            results = []
            for idx in top_indices:
                orig_idx = valid_indices[idx]
                results.append((self._ids[orig_idx], float(valid_scores[idx])))

            return results

    def rebuild(self, id_vec_pairs: list):
        """Rebuild the entire index from a list of (memory_id, numpy_vec) pairs."""
        with self._lock:
            self._ids = []
            if not id_vec_pairs:
                self._matrix = None
                return

            ids, vecs = zip(*id_vec_pairs)
            self._ids = list(ids)
            self._matrix = np.vstack([v.reshape(1, -1) for v in vecs]).astype(np.float32)

        _logger.info(f"Embedding index rebuilt with {len(self._ids)} vectors")

    @property
    def size(self):
        return len(self._ids)
