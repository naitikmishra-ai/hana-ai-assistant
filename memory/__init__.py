"""
memory — Hana's Intelligent Memory System

A 5-layer hybrid memory architecture:
  1. Memory Filter    → importance detection (LLM + heuristic fallback)
  2. Memory Classifier → categorization (fact, preference, habit, event)
  3. Storage Layer     → SQLite + vector embeddings
  4. Retrieval Engine  → semantic + ranked recall
  5. Behavior Engine   → habit learning, prediction, auto-actions

Usage:
    from memory import MemoryManager
    mem = MemoryManager()
    mem.process_input("My name is Naitik")
    relevant = mem.recall("What is my name?")
"""

from memory.manager import MemoryManager

__all__ = ["MemoryManager"]
