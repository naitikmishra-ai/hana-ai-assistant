"""
retrieval.py — Memory retrieval engine with ranked recall.

Combines semantic similarity with importance, recency, and frequency
to surface the most relevant memories for a given user input.
"""

import logging
import time
from datetime import datetime, timezone
from functools import lru_cache

from memory.config import (
    RETRIEVAL_TOP_N, SIMILARITY_THRESHOLD, DUPLICATE_THRESHOLD,
    WEIGHT_SIMILARITY, WEIGHT_IMPORTANCE, WEIGHT_RECENCY, WEIGHT_FREQUENCY,
    MEMORY_CACHE_SIZE,
)

_logger = logging.getLogger("hana.memory")


def _recency_score(last_used_iso: str) -> float:
    """Convert a last-used timestamp to a 0-1 recency score.
    
    Uses exponential decay: score = exp(-days_since_use / 30)
    So memories used today ≈ 1.0, used 30 days ago ≈ 0.37, 90 days ≈ 0.05.
    """
    import math
    try:
        last_used = datetime.fromisoformat(last_used_iso)
        if last_used.tzinfo is None:
            last_used = last_used.replace(tzinfo=timezone.utc)
        days_ago = (datetime.now(timezone.utc) - last_used).total_seconds() / 86400
        return math.exp(-days_ago / 30)
    except Exception:
        return 0.5


def _frequency_score(frequency: int) -> float:
    """Convert raw frequency count to a 0-1 score.
    
    Uses logarithmic scaling: score = log(1 + freq) / log(1 + max_expected)
    Saturates around 20 uses.
    """
    import math
    return min(1.0, math.log(1 + frequency) / math.log(21))


class RetrievalEngine:
    """Ranked memory retrieval with multi-factor scoring."""

    def __init__(self, storage, embedding_index):
        """
        Args:
            storage:         MemoryStorage instance
            embedding_index: EmbeddingIndex instance
        """
        self._storage = storage
        self._index = embedding_index
        self._cache = {}  # simple dict-based cache with TTL
        self._cache_ts = {}

    def get_relevant_memories(self, query_vec, top_n=None) -> list:
        """Retrieve and rank the most relevant memories for a query embedding.
        
        Steps:
          1. Semantic search via embedding index (get candidates)
          2. Fetch full memory records from SQLite
          3. Compute composite score (similarity + importance + recency + frequency)
          4. Return top-N ranked results
        
        Args:
            query_vec: normalized embedding of the user's input
            top_n:     max results (defaults to config)
        
        Returns:
            List of dicts, each containing full memory fields + 'score' and 'similarity'.
        """
        top_n = top_n or RETRIEVAL_TOP_N

        # Step 1: Get candidates from vector index (fetch more than needed for re-ranking)
        candidates = self._index.search(
            query_vec,
            top_k=top_n * 3,  # over-fetch for re-ranking
            threshold=SIMILARITY_THRESHOLD
        )

        if not candidates:
            return []

        # Step 2: Fetch full records and compute composite scores
        scored = []
        for mem_id, sim_score in candidates:
            mem = self._storage.get_memory_by_id(mem_id)
            if mem is None:
                continue

            # Step 3: Multi-factor ranking
            recency = _recency_score(mem["last_used"])
            freq = _frequency_score(mem["frequency"])
            importance = mem["importance"]

            composite = (
                WEIGHT_SIMILARITY * sim_score +
                WEIGHT_IMPORTANCE * importance +
                WEIGHT_RECENCY * recency +
                WEIGHT_FREQUENCY * freq
            )

            mem["score"] = round(composite, 4)
            mem["similarity"] = round(sim_score, 4)
            scored.append(mem)

        # Step 4: Sort by composite score, return top-N
        scored.sort(key=lambda m: m["score"], reverse=True)

        results = scored[:top_n]

        if results:
            _logger.debug(
                f"Retrieved {len(results)} memories "
                f"(top score: {results[0]['score']:.3f}, "
                f"top sim: {results[0]['similarity']:.3f})"
            )

        return results

    def find_duplicate(self, query_vec) -> dict | None:
        """Check if a semantically identical memory already exists.
        
        Returns the existing memory dict if similarity > DUPLICATE_THRESHOLD, else None.
        """
        candidates = self._index.search(
            query_vec,
            top_k=1,
            threshold=DUPLICATE_THRESHOLD
        )

        if candidates:
            mem_id, sim = candidates[0]
            mem = self._storage.get_memory_by_id(mem_id)
            if mem:
                _logger.debug(f"Duplicate found: #{mem_id} (sim={sim:.3f})")
                return mem

        return None

    def find_contradictions(self, key: str, new_value: str, query_vec) -> list:
        """Find memories with the same key but different values (potential contradictions).
        
        Used by the memory guard to prevent storing conflicting facts.
        
        Returns:
            List of memory dicts that may contradict the new value.
        """
        existing = self._storage.find_memories_by_key(key)
        contradictions = []

        for mem in existing:
            if mem["value"].lower().strip() != new_value.lower().strip():
                contradictions.append(mem)

        return contradictions

    def format_for_context(self, memories: list) -> str:
        """Format retrieved memories as concise background context for the LLM.
        
        Presented as natural background info — NOT raw database fields.
        The LLM should treat these as things it already knows, not announce them.
        """
        if not memories:
            return ""

        lines = []
        for mem in memories:
            val = mem['value'].strip()
            # Skip empty or unknown values
            if not val or val.lower() in ('unknown', 'none', 'n/a', ''):
                continue
            lines.append(f"- {mem['key']}: {val}")

        if not lines:
            return ""
        return "[Background knowledge — use naturally, do NOT repeat verbatim]\n" + "\n".join(lines)
