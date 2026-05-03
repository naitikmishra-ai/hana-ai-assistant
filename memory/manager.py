"""
manager.py — Central orchestrator for the memory system.

This is the single public interface. It coordinates all five layers:
  1. Memory Filter    → should_store_memory()
  2. Memory Classifier → classify_memory()
  3. Storage + Embedding → insert / update / dedupe
  4. Retrieval Engine → recall()
  5. Behavior Engine  → habits + evolution

Thread-safe by design. All heavy operations (embedding, LLM calls)
are offloaded to background threads to avoid blocking the main loop.
"""

import re
import logging
import threading
from datetime import datetime, timezone

from memory.config import (
    MIN_WORDS_TO_STORE,
    IMPORTANCE_KEYWORDS,
    CASUAL_PATTERNS,
    MEMORY_TYPES,
    DUPLICATE_THRESHOLD,
)
from memory.storage import MemoryStorage
from memory.embedding import (
    EmbeddingIndex, encode_text, encode_batch,
    embedding_to_bytes, bytes_to_embedding,
)
from memory.retrieval import RetrievalEngine
from memory.habits import HabitEngine
from memory.evolution import EvolutionEngine

_logger = logging.getLogger("hana.memory")

# ── LLM-based filter/classifier (uses Groq if available) ───────────────

def _try_llm_classify(text: str) -> dict | None:
    """Attempt to classify memory using an LLM (Groq).
    
    Returns structured dict or None if LLM is unavailable / fails.
    This is called in a non-blocking way; heuristic is always the fallback.
    """
    try:
        from groq import Groq
        import os
        import json

        api_key = os.getenv("GROQ_API_KEY")
        if not api_key:
            return None

        client = Groq(api_key=api_key)

        prompt = (
            "You are a memory classifier for a personal AI assistant.\n"
            "Analyze the following user statement and determine if it contains "
            "information worth remembering long-term.\n\n"
            f"User statement: \"{text}\"\n\n"
            "If the statement contains a memorable fact, preference, habit, or event, "
            "respond with ONLY a JSON object (no markdown, no explanation):\n"
            '{"store": true, "type": "fact|preference|habit|event", '
            '"key": "short_descriptor", "value": "what_to_remember", '
            '"importance": 0.0-1.0}\n\n'
            "If the statement is casual/irrelevant, respond with ONLY:\n"
            '{"store": false}\n\n'
            "Rules:\n"
            "- type must be exactly one of: fact, preference, habit, event\n"
            "- key should be 2-4 words describing the topic\n"
            "- value should capture the full information\n"
            "- importance: 0.3 = minor, 0.5 = moderate, 0.7 = notable, 0.9 = critical\n"
            "/no_think"
        )

        resp = client.chat.completions.create(
            model="llama-3.3-70b-versatile",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.1,
            max_completion_tokens=256,
        )

        raw = resp.choices[0].message.content.strip()
        # Extract JSON from response (handle potential markdown wrapping)
        json_match = re.search(r'\{.*\}', raw, re.DOTALL)
        if json_match:
            data = json.loads(json_match.group())
            if data.get("store") is False:
                return {"store": False}
            if all(k in data for k in ["type", "key", "value"]):
                return {
                    "store": True,
                    "type": data["type"] if data["type"] in MEMORY_TYPES else "fact",
                    "key": str(data["key"]),
                    "value": str(data["value"]),
                    "importance": float(data.get("importance", 0.5)),
                    "confidence": 0.9,  # LLM classification is high-confidence
                }
    except Exception as e:
        _logger.debug(f"LLM classify failed (falling back to heuristic): {e}")

    return None


# ── Heuristic filter/classifier ─────────────────────────────────────────

def _heuristic_should_store(text: str) -> bool:
    """Quick keyword-based check for memory worthiness."""
    lower = text.lower().strip()

    # Too short
    if len(lower.split()) < MIN_WORDS_TO_STORE:
        return False

    # Casual / throwaway
    if lower in CASUAL_PATTERNS:
        return False
    # Check if the entire text is just a casual phrase (with punctuation)
    clean = re.sub(r'[^\w\s]', '', lower).strip()
    if clean in CASUAL_PATTERNS:
        return False

    # Check for importance keywords
    for keyword in IMPORTANCE_KEYWORDS:
        if keyword in lower:
            return True

    # If nothing matched, default to not storing
    return False


def _heuristic_classify(text: str) -> dict:
    """Classify memory type using pattern matching.
    
    Returns a structured dict with type, key, value, importance, confidence.
    """
    lower = text.lower().strip()
    result = {
        "store": True,
        "type": "fact",
        "key": "",
        "value": text.strip(),
        "importance": 0.5,
        "confidence": 0.5,
    }

    # ── Preference detection ────────────────────────────────────────
    pref_patterns = [
        r"i (?:like|love|enjoy|prefer)\s+(.+)",
        r"i (?:hate|dislike|don't like|can't stand)\s+(.+)",
        r"my (?:favorite|favourite)\s+(?:\w+\s+)?(?:is|are)\s+(.+)",
    ]
    for pat in pref_patterns:
        m = re.search(pat, lower)
        if m:
            result["type"] = "preference"
            result["key"] = m.group(0)[:40]
            result["importance"] = 0.6
            return result

    # ── Habit detection ─────────────────────────────────────────────
    habit_patterns = [
        r"(?:i )?(?:usually|always|every\s+\w+)\s+(.+)",
        r"my routine\s+(?:is|includes)\s+(.+)",
        r"i (?:tend to|normally|regularly)\s+(.+)",
    ]
    for pat in habit_patterns:
        m = re.search(pat, lower)
        if m:
            result["type"] = "habit"
            result["key"] = m.group(0)[:40]
            result["importance"] = 0.6
            return result

    # ── Event detection ─────────────────────────────────────────────
    event_patterns = [
        r"(?:remind me|appointment|meeting|deadline|exam|interview)\s*(.+)?",
        r"(?:tomorrow|next week|next month|on \w+day)\s+(.+)",
    ]
    for pat in event_patterns:
        m = re.search(pat, lower)
        if m:
            result["type"] = "event"
            result["key"] = m.group(0)[:40]
            result["importance"] = 0.7
            return result

    # ── Fact detection (identity, contact, etc.) ────────────────────
    fact_patterns = [
        (r"my name is\s+(\w+)", "user_name"),
        (r"i am\s+(\d+)\s*(?:years? old)?", "user_age"),
        (r"i (?:live|stay) (?:in|at)\s+(.+)", "user_location"),
        (r"i (?:work|study) (?:at|in)\s+(.+)", "user_occupation"),
        (r"my (?:email|phone|number)\s+(?:is)?\s*(.+)", "user_contact"),
        (r"i was born (?:in|on)\s+(.+)", "user_birthday"),
    ]
    for pat, key_name in fact_patterns:
        m = re.search(pat, lower)
        if m:
            result["type"] = "fact"
            result["key"] = key_name
            result["value"] = m.group(1).strip() if m.group(1) else text.strip()
            result["importance"] = 0.8
            result["confidence"] = 0.7
            return result

    # ── Explicit "remember" commands ────────────────────────────────
    remember_match = re.search(r"(?:remember|note|keep in mind)\s+(?:that\s+)?(.+)", lower)
    if remember_match:
        result["key"] = "user_note"
        result["value"] = remember_match.group(1).strip()
        result["importance"] = 0.8
        result["confidence"] = 0.7
        return result

    # ── Default: extract a key from the text ────────────────────────
    words = text.strip().split()
    result["key"] = " ".join(words[:4]).lower()
    return result


# ── Main MemoryManager class ───────────────────────────────────────────

class MemoryManager:
    """Central interface for the entire memory system.
    
    Usage:
        mem = MemoryManager()
        mem.process_input("My name is Naitik")        # filter → classify → store
        memories = mem.recall("What is my name?")       # semantic retrieval
        context = mem.get_context_string("some query")  # for LLM injection
        habits = mem.check_habits()                     # time-based suggestions
    """

    def __init__(self):
        # Layer 3: Storage
        self._storage = MemoryStorage()

        # Layer 2: Embedding index
        self._index = EmbeddingIndex()

        # Layer 4: Retrieval engine
        self._retrieval = RetrievalEngine(self._storage, self._index)

        # Layer 5a: Habit engine
        self._habits = HabitEngine(self._storage)

        # Layer 5b: Evolution engine
        self._evolution = EvolutionEngine(self._storage)

        # Rebuild the embedding index from persisted data
        self._rebuild_index()

        # Run a decay sweep on startup (non-blocking)
        threading.Thread(target=self._startup_maintenance, daemon=True).start()

        _logger.info("MemoryManager initialized")

    def _rebuild_index(self):
        """Reconstruct the in-memory embedding index from SQLite."""
        stored = self._storage.get_all_embeddings()
        if stored:
            pairs = [(mem_id, bytes_to_embedding(blob)) for mem_id, blob in stored]
            self._index.rebuild(pairs)
            _logger.info(f"Rebuilt index: {len(pairs)} embeddings loaded")

    def _startup_maintenance(self):
        """Run periodic maintenance tasks on startup."""
        try:
            decayed, pruned = self._evolution.run_decay_sweep()
            if decayed or pruned:
                _logger.info(f"Startup maintenance: {decayed} decayed, {pruned} pruned")
        except Exception as e:
            _logger.error(f"Startup maintenance failed: {e}")

    # ── Layer 1: Memory Filter ──────────────────────────────────────

    def should_store_memory(self, text: str) -> bool:
        """Determine if user input contains memory-worthy information.
        
        Uses LLM classification first, falls back to heuristics.
        """
        if not text or len(text.strip()) < 3:
            return False

        # Quick heuristic pre-filter
        if _heuristic_should_store(text):
            return True

        return False

    # ── Layer 2: Memory Classification ──────────────────────────────

    def classify_memory(self, text: str) -> dict:
        """Classify user input into structured memory format.
        
        Tries LLM first for high-quality classification,
        falls back to heuristic pattern matching.
        
        Returns:
            {
                "store": bool,
                "type": "fact|preference|habit|event",
                "key": str,
                "value": str,
                "importance": float,
                "confidence": float,
            }
        """
        # Try LLM classification (non-blocking with timeout)
        llm_result = [None]
        def _llm_thread():
            llm_result[0] = _try_llm_classify(text)

        t = threading.Thread(target=_llm_thread, daemon=True)
        t.start()
        t.join(timeout=3.0)  # Wait max 3 seconds for LLM

        if llm_result[0] is not None:
            _logger.debug(f"LLM classification: {llm_result[0]}")
            return llm_result[0]

        # Fallback to heuristic
        result = _heuristic_classify(text)
        _logger.debug(f"Heuristic classification: {result}")
        return result

    # ── Main processing pipeline ────────────────────────────────────

    def process_input(self, user_input: str):
        """Process user input through the full memory pipeline.
        
        Called from the main loop after each user message.
        Pipeline:
          1. Check if input is memory-worthy
          2. Classify the memory
          3. Generate embedding
          4. Check for duplicates / contradictions
          5. Insert or update
          6. Track habits
        
        This runs in a background thread to avoid blocking the conversation.
        """
        def _process():
            try:
                # Step 1: Filter
                if not self.should_store_memory(user_input):
                    _logger.debug(f"Filtered out: {user_input[:60]}")
                    # Still track habits even for filtered messages
                    self._habits.update_habits(user_input)
                    return

                # Step 2: Classify
                classification = self.classify_memory(user_input)
                if not classification.get("store", True):
                    _logger.debug(f"Classifier rejected: {user_input[:60]}")
                    self._habits.update_habits(user_input)
                    return

                mem_type = classification["type"]
                key = classification["key"]
                value = classification["value"]
                importance = classification.get("importance", 0.5)

                # Step 3: Generate embedding
                embedding = encode_text(f"{key}: {value}")

                # Step 4: Duplicate check
                duplicate = self._retrieval.find_duplicate(embedding)
                if duplicate:
                    # Update existing instead of creating new
                    _logger.info(f"Duplicate detected, updating #{duplicate['id']}")
                    self._evolution.overwrite_outdated(
                        duplicate["id"],
                        new_value=value,
                        new_importance=max(importance, duplicate["importance"])
                    )
                    self._evolution.reinforce_memory(duplicate["id"])
                    self._habits.update_habits(user_input)
                    return

                # Step 4b: Contradiction check (for facts)
                if mem_type == "fact":
                    contradictions = self._retrieval.find_contradictions(key, value, embedding)
                    for old_mem in contradictions:
                        _logger.info(
                            f"Contradiction: #{old_mem['id']} ({old_mem['value'][:30]}) "
                            f"→ overwriting with: {value[:30]}"
                        )
                        self._evolution.overwrite_outdated(old_mem["id"], value, importance)
                        # Update embedding for the overwritten memory
                        self._storage.store_embedding(
                            old_mem["id"],
                            embedding_to_bytes(embedding)
                        )
                        self._index.remove(old_mem["id"])
                        self._index.add(old_mem["id"], embedding)
                        self._habits.update_habits(user_input)
                        return  # Already handled via overwrite

                # Step 5: Insert new memory
                mem_id = self._storage.insert_memory(mem_type, key, value, importance)

                # Store embedding
                self._storage.store_embedding(mem_id, embedding_to_bytes(embedding))
                self._index.add(mem_id, embedding)

                _logger.info(
                    f"Stored memory #{mem_id}: [{mem_type}] "
                    f"{key} = {value[:50]} (imp: {importance:.2f})"
                )

                # Step 6: Track habits
                self._habits.update_habits(user_input)

            except Exception as e:
                _logger.error(f"Memory processing failed: {e}", exc_info=True)

        # Run in background to avoid blocking the conversation loop
        threading.Thread(target=_process, daemon=True).start()

    # ── Layer 4: Retrieval ──────────────────────────────────────────

    def recall(self, query: str, top_n: int = None) -> list:
        """Retrieve memories relevant to a query.
        
        Args:
            query: the user's current input or a search query
            top_n: max results to return
        
        Returns:
            List of memory dicts with 'score' and 'similarity' fields.
        """
        try:
            query_vec = encode_text(query)
            results = self._retrieval.get_relevant_memories(query_vec, top_n)

            # Fallback: if semantic search returns nothing, try keyword-based
            if not results:
                results = self._keyword_recall(query, top_n or 5)

            # Reinforce retrieved memories (they're being used)
            for mem in results:
                threading.Thread(
                    target=self._evolution.reinforce_memory,
                    args=(mem["id"],),
                    daemon=True
                ).start()

            return results
        except Exception as e:
            _logger.error(f"Recall failed: {e}")
            return []

    def _keyword_recall(self, query: str, top_n: int = 5) -> list:
        """Fallback keyword-based recall when semantic search returns nothing.
        
        Searches memory keys and values for words from the query.
        """
        try:
            words = [w.lower() for w in query.split() if len(w) > 2]
            if not words:
                return []

            all_mems = self._storage.get_all_memories()
            scored = []
            for mem in all_mems:
                key_lower = mem["key"].lower()
                val_lower = mem["value"].lower()
                hits = sum(1 for w in words if w in key_lower or w in val_lower)
                if hits > 0:
                    mem["score"] = hits * 0.3 + mem["importance"]
                    mem["similarity"] = 0.0
                    scored.append(mem)

            scored.sort(key=lambda m: m["score"], reverse=True)
            return scored[:top_n]
        except Exception:
            return []

    def get_identity_facts(self) -> list:
        """Always-available critical personal facts (name, age, birthday, etc.).
        
        Fetched directly from SQLite by key, bypassing the unreliable
        cosine similarity search. These facts should ALWAYS be in context.
        """
        identity_keys = [
            "user_name", "User Name", "user_age", "user age",
            "user_birthday", "User Birthday", "user_location",
            "user_occupation", "user profession", "user_contact",
        ]
        facts = []
        seen_ids = set()
        for key in identity_keys:
            matches = self._storage.find_memories_by_key(key)
            for mem in matches:
                if mem["id"] not in seen_ids:
                    seen_ids.add(mem["id"])
                    facts.append(mem)
        return facts

    def get_context_string(self, query: str) -> str:
        """Get formatted memory context for LLM injection.
        
        Always includes identity facts (name, age, etc.) so Hana
        never forgets who she's talking to. Then adds semantic results.
        """
        # Always include identity facts
        identity = self.get_identity_facts()
        identity_ids = {m["id"] for m in identity}

        # Semantic + keyword recall
        recalled = self.recall(query)

        # Merge: identity first, then recalled (without dupes)
        all_memories = identity[:]
        for mem in recalled:
            if mem["id"] not in identity_ids:
                all_memories.append(mem)

        memory_context = self._retrieval.format_for_context(all_memories)

        # Also include habit summary if available
        habit_context = self._habits.get_habit_summary()

        parts = []
        if memory_context:
            parts.append(memory_context)
        if habit_context:
            parts.append(f"[Learned Habits]\n{habit_context}")

        return "\n".join(parts)

    # ── Layer 5: Habits ─────────────────────────────────────────────

    def check_habits(self) -> list:
        """Check if any habits should be suggested now.
        
        Returns list of suggestion dicts with 'action' and 'message' fields.
        """
        return self._habits.check_and_trigger_habits()

    # ── Statistics & Debug ──────────────────────────────────────────

    def get_stats(self) -> dict:
        """Get memory system statistics."""
        stats = self._evolution.get_stats()
        stats["embedding_index_size"] = self._index.size
        stats["habits"] = len(self._storage.get_all_habits())
        return stats

    def shutdown(self):
        """Graceful shutdown."""
        self._storage.shutdown()
        _logger.info("MemoryManager shut down")
