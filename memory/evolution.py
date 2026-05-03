"""
evolution.py — Memory evolution: decay, reinforcement, and cleanup.

Ensures the memory system stays healthy over time by:
  - Decaying importance of unused memories
  - Reinforcing importance of frequently-used memories
  - Overwriting outdated preferences/facts
  - Pruning low-importance dead memories
"""

import logging
import math
from datetime import datetime, timezone

from memory.config import (
    IMPORTANCE_DECAY_RATE,
    IMPORTANCE_REINFORCEMENT,
    MIN_IMPORTANCE,
    MAX_IMPORTANCE,
)

_logger = logging.getLogger("hana.memory")


def compute_decay(current_importance: float, days_since_use: float) -> float:
    """Apply time-based importance decay.
    
    Uses linear decay with a floor:
        new_importance = max(MIN_IMPORTANCE, current - (DECAY_RATE * days))
    
    This is gentler than exponential decay, giving memories a longer useful life.
    """
    decayed = current_importance - (IMPORTANCE_DECAY_RATE * days_since_use)
    return max(MIN_IMPORTANCE, min(MAX_IMPORTANCE, decayed))


def compute_reinforcement(current_importance: float) -> float:
    """Boost importance when a memory is reused.
    
    Uses diminishing returns: the closer to MAX, the smaller the boost.
    """
    headroom = MAX_IMPORTANCE - current_importance
    boost = IMPORTANCE_REINFORCEMENT * (headroom / MAX_IMPORTANCE)
    return min(MAX_IMPORTANCE, current_importance + boost)


class EvolutionEngine:
    """Manages the lifecycle of memories over time."""

    def __init__(self, storage):
        """
        Args:
            storage: MemoryStorage instance
        """
        self._storage = storage

    def reinforce_memory(self, mem_id: int):
        """Boost a memory's importance when it's retrieved and used.
        
        Called by the retrieval engine when a memory is surfaced.
        """
        mem = self._storage.get_memory_by_id(mem_id)
        if mem is None:
            return

        new_importance = compute_reinforcement(mem["importance"])
        self._storage.update_memory(
            mem_id,
            importance=new_importance,
            bump_frequency=True
        )
        _logger.debug(
            f"Reinforced memory #{mem_id}: "
            f"{mem['importance']:.3f} → {new_importance:.3f}"
        )

    def run_decay_sweep(self):
        """Apply importance decay to all memories based on time since last use.
        
        Should be called periodically (e.g., once per session start or daily).
        
        Returns:
            (decayed_count, pruned_count) tuple
        """
        memories = self._storage.get_all_memories()
        now = datetime.now(timezone.utc)
        updates = []
        decayed_count = 0

        for mem in memories:
            try:
                last_used = datetime.fromisoformat(mem["last_used"])
                if last_used.tzinfo is None:
                    last_used = last_used.replace(tzinfo=timezone.utc)
            except (ValueError, TypeError):
                continue

            days_since = (now - last_used).total_seconds() / 86400

            if days_since < 1.0:
                continue  # Skip recently-used memories

            new_importance = compute_decay(mem["importance"], days_since)

            if abs(new_importance - mem["importance"]) > 0.001:
                updates.append((mem["id"], new_importance))
                decayed_count += 1

        if updates:
            self._storage.bulk_update_importance(updates)
            _logger.info(f"Decay sweep: {decayed_count} memories decayed")

        # Prune dead memories (below minimum importance)
        pruned = self._storage.delete_low_importance(MIN_IMPORTANCE)

        return decayed_count, pruned

    def overwrite_outdated(self, mem_id: int, new_value: str, new_importance: float = None):
        """Replace the value of an existing memory (e.g., updated preference).
        
        Used when the user states a new preference that contradicts an old one.
        """
        mem = self._storage.get_memory_by_id(mem_id)
        if mem is None:
            return

        old_value = mem["value"]
        self._storage.update_memory(
            mem_id,
            value=new_value,
            importance=new_importance or mem["importance"],
            bump_frequency=True
        )
        _logger.info(
            f"Overwrite memory #{mem_id}: "
            f"'{old_value[:40]}' → '{new_value[:40]}'"
        )

    def get_stats(self) -> dict:
        """Return memory system health statistics."""
        memories = self._storage.get_all_memories()
        if not memories:
            return {
                "total": 0,
                "by_type": {},
                "avg_importance": 0,
                "oldest_days": 0,
            }

        now = datetime.now(timezone.utc)
        by_type = {}
        importances = []
        oldest_days = 0

        for mem in memories:
            t = mem["type"]
            by_type[t] = by_type.get(t, 0) + 1
            importances.append(mem["importance"])
            try:
                created = datetime.fromisoformat(mem["created_at"])
                if created.tzinfo is None:
                    created = created.replace(tzinfo=timezone.utc)
                days = (now - created).total_seconds() / 86400
                oldest_days = max(oldest_days, days)
            except Exception:
                pass

        return {
            "total": len(memories),
            "by_type": by_type,
            "avg_importance": round(sum(importances) / len(importances), 3),
            "oldest_days": round(oldest_days, 1),
        }
