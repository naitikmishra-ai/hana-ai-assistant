"""
config.py — Tunable parameters for the memory system.

All thresholds, decay rates, and limits are centralized here
so the system can be retuned without touching implementation code.
"""

import os

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ── Database ────────────────────────────────────────────────────────────
DB_PATH = os.path.join(BASE_DIR, "memory.db")

# ── Embedding model ─────────────────────────────────────────────────────
# Using all-MiniLM-L6-v2: only 80MB, fast on CPU, good semantic quality.
EMBEDDING_MODEL = "all-MiniLM-L6-v2"
EMBEDDING_DIM = 384          # output dimension of the model above

# ── Memory Filter ───────────────────────────────────────────────────────
# Minimum word count to even consider storing
MIN_WORDS_TO_STORE = 3

# Heuristic importance keywords (if LLM filter unavailable)
IMPORTANCE_KEYWORDS = [
    # Personal identity
    "my name is", "i am", "i'm", "i live", "i work", "i study",
    "my age", "my birthday", "i was born", "my email", "my phone",
    # Preferences
    "i like", "i love", "i hate", "i prefer", "i enjoy", "i don't like",
    "my favorite", "my favourite", "i always", "i never",
    # Habits / routines
    "every day", "every morning", "every night", "usually", "i always",
    "i tend to", "my routine", "i wake up", "i go to bed",
    # Events
    "remind me", "tomorrow", "next week", "on monday", "on tuesday",
    "appointment", "meeting", "deadline", "exam", "interview",
    # Facts / knowledge
    "remember this", "remember that", "note that", "keep in mind",
    "important:", "fyi", "by the way",
    # Commands that reveal intent
    "set alarm", "open", "play", "search for",
]

# Phrases that indicate casual / throw-away conversation
CASUAL_PATTERNS = [
    "hi", "hello", "hey", "bye", "thanks", "thank you", "ok", "okay",
    "hmm", "haha", "lol", "yes", "no", "yeah", "nah", "sure",
    "good morning", "good night", "how are you", "what's up",
    "nothing", "never mind", "nvm", "idk",
]

# ── Memory Classification ──────────────────────────────────────────────
MEMORY_TYPES = ["fact", "preference", "habit", "event"]

# ── Retrieval ───────────────────────────────────────────────────────────
RETRIEVAL_TOP_N = 5           # max memories to retrieve per query
SIMILARITY_THRESHOLD = 0.20   # minimum cosine similarity to include
DUPLICATE_THRESHOLD = 0.85    # similarity above this = duplicate

# Ranking weights (must sum to 1.0)
WEIGHT_SIMILARITY = 0.50
WEIGHT_IMPORTANCE = 0.25
WEIGHT_RECENCY = 0.15
WEIGHT_FREQUENCY = 0.10

# ── Memory Evolution ───────────────────────────────────────────────────
IMPORTANCE_DECAY_RATE = 0.02       # decay per day of non-use
IMPORTANCE_REINFORCEMENT = 0.1     # boost on each reuse
MIN_IMPORTANCE = 0.05              # floor — below this, memory is prunable
MAX_IMPORTANCE = 1.0               # ceiling

# ── Habit System ────────────────────────────────────────────────────────
HABIT_FREQUENCY_THRESHOLD = 3      # times an action must repeat to become a habit
HABIT_TIME_WINDOW_MINUTES = 60     # time-of-day matching window (±30 min)
HABIT_SUGGESTION_COOLDOWN = 300    # seconds between suggesting the same habit

# ── Performance ─────────────────────────────────────────────────────────
MEMORY_CACHE_SIZE = 64             # LRU cache entries for frequent recalls
EMBEDDING_BATCH_SIZE = 16          # batch size for bulk embedding ops

# ── Logging ─────────────────────────────────────────────────────────────
LOG_DIR = os.path.join(BASE_DIR, "logs")
MEMORY_LOG_FILE = os.path.join(LOG_DIR, "memory.log")
DEBUG_MODE = os.getenv("HANA_MEMORY_DEBUG", "0") == "1"
