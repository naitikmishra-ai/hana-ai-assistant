"""
simple_memory.py — Dead-simple, reliable memory for Hana.

Two files on disk:
  identity.json        — personal facts (name, age, birthday, etc.)
  conversations.jsonl   — timestamped log of ALL messages

No ML models, no embeddings, no vector index, no cosine similarity.
Just files + regex + keyword search. Works 100% of the time.
"""

import json
import os
import re
import threading
from datetime import datetime, timedelta

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "memory_data")
CONVERSATIONS_FILE = os.path.join(DATA_DIR, "conversations.jsonl")
IDENTITY_FILE = os.path.join(DATA_DIR, "identity.json")
MAX_HISTORY = 5000  # max lines to keep in conversation log

os.makedirs(DATA_DIR, exist_ok=True)

_lock = threading.Lock()


# ═══════════════════════════════════════════════════════════════════════
#  IDENTITY FACTS  (always available, survives restart)
# ═══════════════════════════════════════════════════════════════════════

_IDENTITY_PATTERNS = [
    # Name
    (r"my name is (\w+)", "name"),
    (r"call me (\w+)", "name"),
    (r"i'm (\w+)(?:\s|$|,|\.)", "name"),
    (r"mera naam (\w+)", "name"),
    # Age
    (r"i am (\d{1,2})\s*(?:years?\s*old)?", "age"),
    (r"my age is (\d{1,2})", "age"),
    (r"i'm (\d{1,2})\s*(?:years?\s*old)", "age"),
    (r"meri age (\d{1,2})", "age"),
    (r"meri umar (\d{1,2})", "age"),
    # Birthday
    (r"my birthday is (?:on )?(.+?)(?:\.|!|$)", "birthday"),
    (r"born on (.+?)(?:\.|!|$)", "birthday"),
    (r"(?:it's|its|it is) (\d{1,2}(?:st|nd|rd|th)?\s+\w+)", "birthday"),
    (r"mera birthday (.+?)(?:\.|!|$)", "birthday"),
    # Location
    (r"i (?:live|stay) (?:in|at) (.+?)(?:\.|!|$)", "location"),
    (r"i'm from (.+?)(?:\.|!|$)", "location"),
    # Profession / Education
    (r"i (?:work|study) (?:at|in|as) (.+?)(?:\.|!|$)", "profession"),
    (r"i am (?:a |an )?(\w[\w\s]{2,20}?)(?:\.|!|,|$)", "profession"),
    (r"my job is (.+?)(?:\.|!|$)", "profession"),
    # Contact
    (r"my email is (.+?)(?:\.|!|$)", "email"),
    (r"my (?:phone|number) (?:is )?(.+?)(?:\.|!|$)", "phone"),
]

# Words that shouldn't be captured as names
_NOT_NAMES = {
    "bored", "tired", "fine", "good", "ok", "done", "back", "here",
    "sorry", "not", "just", "gonna", "going", "sure", "happy", "sad",
    "hungry", "sleepy", "excited", "ready", "late", "early", "free",
    "busy", "home", "coming", "leaving", "working", "studying",
}

# Words that shouldn't be captured as profession when short
_NOT_PROFESSION = {
    "bored", "tired", "fine", "good", "ok", "done", "happy", "sad",
    "hungry", "sleepy", "excited", "ready", "not", "just", "here",
    "back", "going", "coming", "sure", "sorry",
}


def load_identity() -> dict:
    """Load identity facts from disk."""
    try:
        if os.path.exists(IDENTITY_FILE):
            with open(IDENTITY_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
    except Exception:
        pass
    return {}


def save_identity(data: dict):
    """Save identity facts to disk."""
    with _lock:
        with open(IDENTITY_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)


def extract_identity(text: str) -> bool:
    """Try to extract identity facts from user text. Returns True if anything new found."""
    lower = text.lower().strip()
    identity = load_identity()
    changed = False

    for pattern, key in _IDENTITY_PATTERNS:
        m = re.search(pattern, lower)
        if not m:
            continue
        value = m.group(1).strip().rstrip(".,!?")
        if not value or len(value) < 2:
            continue

        # Filter bad captures
        if key == "name" and value.lower() in _NOT_NAMES:
            continue
        if key == "profession" and value.lower() in _NOT_PROFESSION:
            continue

        # Clean up
        if key == "name":
            value = value.title()
        if key == "age":
            value = value + " years old"

        # Only update if different
        if identity.get(key) != value:
            identity[key] = value
            changed = True

    if changed:
        save_identity(identity)
    return changed


# ═══════════════════════════════════════════════════════════════════════
#  CONVERSATION LOG  (append-only, timestamped)
# ═══════════════════════════════════════════════════════════════════════

def store_message(role: str, text: str):
    """Append a message to the conversation log and extract identity facts."""
    if not text or not text.strip():
        return
    entry = {
        "ts": datetime.now().isoformat(),
        "role": role,
        "text": text.strip()[:2000],  # cap individual message length
    }
    with _lock:
        with open(CONVERSATIONS_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")

    # Extract identity from user messages (background)
    if role == "user":
        threading.Thread(target=extract_identity, args=(text,), daemon=True).start()


def _load_conversations(max_lines=None) -> list:
    """Load conversation entries from disk."""
    max_lines = max_lines or MAX_HISTORY
    if not os.path.exists(CONVERSATIONS_FILE):
        return []

    entries = []
    try:
        with open(CONVERSATIONS_FILE, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
    except Exception:
        return []

    return entries[-max_lines:]


# ═══════════════════════════════════════════════════════════════════════
#  RECALL  (keyword + date search)
# ═══════════════════════════════════════════════════════════════════════

_STOP_WORDS = {
    "i", "me", "my", "the", "a", "an", "is", "was", "are", "were",
    "do", "did", "does", "have", "has", "had", "what", "when", "where",
    "who", "how", "why", "can", "you", "your", "tell", "know", "about",
    "remember", "recall", "that", "this", "it", "to", "in", "on", "at",
    "of", "for", "and", "or", "but", "not", "with", "from", "be", "been",
    "we", "they", "he", "she", "her", "his", "its", "our", "their",
    "will", "would", "should", "could", "may", "might", "shall", "must",
    "so", "if", "then", "than", "just", "also", "very", "too", "up",
    "kya", "hai", "ho", "ka", "ki", "ke", "ko", "se", "ne", "mera",
    "meri", "mere", "tum", "tumhe", "tumhara", "aap", "ye", "wo",
}


def _parse_date_range(query: str):
    """Check if query asks about a specific time period."""
    lower = query.lower()
    now = datetime.now()

    if "today" in lower:
        start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        return start, now
    if "yesterday" in lower:
        start = (now - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        end = start.replace(hour=23, minute=59, second=59)
        return start, end
    if "last week" in lower or "previous week" in lower:
        return now - timedelta(days=7), now
    if "this week" in lower:
        start = now - timedelta(days=now.weekday())
        return start.replace(hour=0, minute=0, second=0, microsecond=0), now
    if "last month" in lower or "previous month" in lower:
        return now - timedelta(days=30), now
    if "this month" in lower:
        return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0), now

    return None, None


def recall(query: str, max_results: int = 8) -> list:
    """Search conversation history by keywords + date filtering."""
    entries = _load_conversations()
    if not entries:
        return []

    date_start, date_end = _parse_date_range(query)
    keywords = [w.lower() for w in query.split()
                if w.lower() not in _STOP_WORDS and len(w) > 1]

    results = []
    for entry in entries:
        if entry["role"] != "user":
            continue

        # Date filter
        if date_start and date_end:
            try:
                entry_dt = datetime.fromisoformat(entry["ts"])
                if not (date_start <= entry_dt <= date_end):
                    continue
            except Exception:
                continue

        text_lower = entry["text"].lower()

        # Keyword match
        hits = sum(1 for kw in keywords if kw in text_lower) if keywords else 0

        # Include if: has keyword hits, or date query matched, or no specific search
        if hits > 0 or (date_start and date_end):
            results.append({
                "text": entry["text"],
                "ts": entry["ts"],
                "hits": hits,
            })

    results.sort(key=lambda x: (x["hits"], x["ts"]), reverse=True)
    return results[:max_results]


# ═══════════════════════════════════════════════════════════════════════
#  CONTEXT FOR LLM  (what gets injected into the prompt)
# ═══════════════════════════════════════════════════════════════════════

def get_context(query: str = "") -> str:
    """Full memory context for LLM injection."""
    parts = []

    # Always include identity
    identity = load_identity()
    if identity:
        id_lines = [f"- {k}: {v}" for k, v in identity.items() if v]
        if id_lines:
            parts.append("About the user:\n" + "\n".join(id_lines))

    # Recalled past conversations
    if query:
        memories = recall(query)
        if memories:
            mem_lines = []
            for m in memories[:6]:
                try:
                    dt = datetime.fromisoformat(m["ts"])
                    date_str = dt.strftime("%b %d, %I:%M %p")
                except Exception:
                    date_str = "?"
                mem_lines.append(f"- [{date_str}] user said: {m['text'][:200]}")
            if mem_lines:
                parts.append("Relevant past conversations:\n" + "\n".join(mem_lines))

    if not parts:
        return ""
    return "[Background knowledge — use naturally, do NOT repeat verbatim]\n" + "\n\n".join(parts)


def get_identity_only() -> str:
    """Just identity facts — ultra lightweight for casual messages."""
    identity = load_identity()
    if not identity:
        return ""
    lines = [f"- {k}: {v}" for k, v in identity.items() if v]
    if not lines:
        return ""
    return ("[Background knowledge — use naturally, do NOT repeat verbatim]\n"
            "About the user:\n" + "\n".join(lines))
