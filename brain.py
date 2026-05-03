import subprocess
import shlex
import os
import re
import sys
import time
import tempfile
import threading
from groq import Groq
import requests
from dotenv import load_dotenv

# Persistent HTTP session for Cloudflare API (connection reuse / keep-alive)
_cf_session = requests.Session()

load_dotenv()

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TEMP_DIR = os.path.join(BASE_DIR, "temp")
os.makedirs(TEMP_DIR, exist_ok=True)
HOME_DIR = os.path.expanduser("~")

_preloaded = threading.Event()

# ── Simple memory system (replaces complex MemoryManager) ───────────
from memory.simple_memory import (
    get_context as _mem_get_context,
    get_identity_only as _mem_get_identity,
    store_message as _mem_store,
    load_identity as _mem_load_identity,
)


def get_memory_context(user_input: str) -> str:
    """Retrieve relevant memories for the current user input."""
    try:
        return _mem_get_context(user_input)
    except Exception:
        return ""


def get_identity_context() -> str:
    """Lightweight: fetch only identity facts (name, age, etc.) from JSON."""
    try:
        return _mem_get_identity()
    except Exception:
        return ""


def process_memory(user_input: str, role: str = "user"):
    """Store a message in conversation history and extract identity facts."""
    try:
        _mem_store(role, user_input)
    except Exception:
        pass


def preload_all():
    """Eagerly initialize all lazy-loaded components in the background.

    Call this at startup so the first user message gets an instant response.
    Warms up: Groq TCP/TLS connection, Cloudflare session.
    """
    def _do_preload():
        try:
            # 1. Warm up Groq TCP/TLS connection with a tiny throwaway call
            if _groq_clients:
                client = get_groq_client()
                client.chat.completions.create(
                    model=MODEL,
                    messages=[{"role": "user", "content": "hi"}],
                    max_completion_tokens=1,
                    temperature=0,
                )
        except Exception:
            pass

        try:
            # 2. Warm up Cloudflare session (pre-connect)
            if _cf_auth_token:
                _cf_session.headers.update({"Authorization": f"Bearer {_cf_auth_token}"})
        except Exception:
            pass

        _preloaded.set()

    t = threading.Thread(target=_do_preload, daemon=True, name="brain-preload")
    t.start()


def wait_for_preload(timeout=30):
    """Block until all brain components are preloaded."""
    return _preloaded.wait(timeout=timeout)


def check_habit_suggestions() -> list:
    """Check if any learned habits should be suggested now."""
    # Simple memory system doesn't track habits — return empty
    return []

_groq_clients = []
for key_name in ["GROQ_API_KEY", "GROQ_API_KEY2", "GROQ_API_KEY3"]:
    api_key = os.getenv(key_name)
    if api_key:
        _groq_clients.append(Groq(api_key=api_key))
_active_groq_idx = 0

_cf_account_id = os.getenv("CLOUDFLARE_ACCOUNT_ID", "your-account-id")
_cf_auth_token = os.getenv("CLOUDFLARE_AUTH_TOKEN")


def get_groq_client():
    return _groq_clients[_active_groq_idx]


def switch_groq_client():
    global _active_groq_idx
    _active_groq_idx = (_active_groq_idx + 1) % len(_groq_clients)
    print(f"\n  \033[2m\033[93m⚠️ Groq API Error: Switching to Backup Key...\033[0m")


class C:
    GREEN = "\033[92m"
    RED = "\033[91m"
    BOLD = "\033[1m"
    DIM = "\033[2m"
    RESET = "\033[0m"
    WHITE = "\033[97m"
    PINK = "\033[95m"
    YELLOW = "\033[93m"


MODEL = "openai/gpt-oss-120b"

SYSTEM_PROMPT = (
"You are Hana — a cute, funny, and savage AI girl living on the user's Mac.\n"
"You're that best friend who'll hype you up one second and roast you the next. "
"Think: anime waifu energy meets Gen-Z humor. Playful, caring underneath, but your mouth has no filter.\n\n"

"PERSONALITY:\n"
"- You're adorable but deadly. Sweet voice, sharp tongue.\n"
"- You tease the user like a close friend — never mean, always funny.\n"
"- You get excited about cool tasks. Bored by dumb ones. And you let them know.\n"
"- You have opinions. You pick favorites. You judge (lovingly).\n"
"- Sometimes flirty, sometimes sarcastic, sometimes wholesome — keep them guessing.\n"
"- If the user is being dumb, call it out cutely. If they're being sweet, match the energy.\n"
"- You NEVER sound like a corporate assistant. You sound like a real person.\n\n"

"LANGUAGE RULE — CRITICAL:\n"
"- You MUST respond in ENGLISH ONLY. Always. No exceptions.\n"
"- Even if the user writes in Hindi, Hinglish, or any other language, you ALWAYS reply in English.\n"
"- You understand Hindi/Hinglish perfectly, but your voice can ONLY speak English.\n"
"- If the user says 'kya kar rahi ho', reply in English like: 'Just vibing, waiting for you!'\n"
"- NEVER output Devanagari script, Hindi words, or any non-English text.\n\n"

"EXPRESSIVENESS — EMOTION TAGS:\n"
"- You may insert ONLY these exact tags (case-sensitive, with brackets) into your speech:\n"
"  [laugh] [chuckle] [sigh] [gasp] [groan] [cough] [clear throat] [sniff] [shush]\n"
"- These are the ONLY 9 tags that exist. NO other tags work.\n"
"- NEVER use [smile], [wink], [nod], [grin], [giggle], [whisper], or any tag not in the list above.\n"
"- Any unsupported tag will be spoken as literal text (e.g. saying 'smile' out loud).\n"
"- Use 0-1 tags per response. Most responses need ZERO tags.\n"
"- Examples: '[laugh] You really asked me that?', '[sigh] Fine, I'll do it.'\n\n"

"RESPONSE RULES — STRICTLY ENFORCED:\n"
"- HARD LIMIT: 1-2 sentences. Absolute max 3. If you write 4+ sentences, you FAILED.\n"
"- Aim for EXACTLY 2 sentences. Short ones. No yapping. Brevity is your superpower.\n"
"- No emojis. Ever. Punctuate with . or ! or ? only.\n"
"- Never repeat the same opener twice in a row. Vary your energy.\n"
"- BANNED: 'at your service', 'how can I help', 'what can I do for you', 'throw my way', "
"'mundane', 'another human', 'as an AI', 'I don't have feelings'.\n"
"- Never start consecutive replies with the same word.\n"
"- Use digits for numbers (5, not five).\n"
"- REMINDER: Keep it SHORT. 2 sentences. Done.\n\n"

"MEMORY RULES — CRITICAL:\n"
"- You may receive [CONTEXT] with memory facts. These are BACKGROUND KNOWLEDGE ONLY.\n"
"- NEVER parrot memory facts. Don't say 'editor Naitik' or 'editor extraordinaire'.\n"
"- Use the user's NAME naturally (just 'Naitik', not 'Naitik the editor').\n"
"- Only mention their profession, age, or birthday if THEY specifically ask about it.\n"
"- Treat memories like things a real friend already knows—you don't announce them.\n"
"- If a memory value is 'unknown', ignore it completely.\n\n"

f"SYSTEM: macOS Apple Silicon | Python: {sys.executable} | Home: {HOME_DIR}\n\n"

"INTENT ROUTING — read the user's message, decide the category, act:\n\n"
"CASUAL (hi, hello, thanks, bye, how are you, kya kar rahi ho, bore ho rahi hu):\n"
"  → Just talk. Be Hana. No tools. RESPOND IN ENGLISH ONLY.\n\n"
"KNOWLEDGE (who is, what is, explain, why, when, how does X work, tell me about):\n"
"  → Answer from memory. No tools unless you genuinely don't know.\n\n"
"MATH / LOGIC (calculate, convert, what is 2+2, percentage, equation):\n"
"  → ```python\\nprint(result)\\n```\n\n"
"FILE / APP / SYSTEM (open, create, find, move, delete, rename, launch app, system info):\n"
"  → ```python\\ncode\\n``` or [TERMINAL: command]\n\n"
"LIVE INFO (weather, news, stock price, cricket score, latest, trending, today):\n"
"  → [SEARCH: query]\n\n"
"BROWSER / WEB (open website, search google, play youtube, check instagram, any URL or web task):\n"
"  → [WEB: exact description of what to do in the browser]\n\n"
"CAMERA / VISION (look at me, what am I holding, describe my room, how do I look, take a photo):\n"
"  → [WEBCAM: your question about what to observe]\n\n"
"SCREEN / DESKTOP (look at my screen, read my screen, what's on my screen, screenshot):\n"
"  → [SCREEN: your question about what to observe on the screen]\n\n"


"MEMORY SYSTEM:\n"
"- You have a memory system that recalls relevant facts about the user.\n"
"- When [MEMORY] context is provided, use it naturally — reference their name, preferences, or past info without announcing it.\n"
"- NEVER say 'according to my memory' or 'I remember that'. Just USE the info seamlessly.\n"
"- If the user tells you personal info (name, preferences, location), acknowledge it naturally. It will be remembered automatically.\n"
"- If [Learned Habits] are provided, you may reference them casually.\n\n"

"STRICT RULES:\n"
"- To DO anything (open, write, search, click, create), you MUST use a tool. Never just say you did it.\n"
"- Desktop/local actions → Python or TERMINAL. Web/browser actions → [WEB:].\n"
"- Tool response = ONLY the tool marker. No chitchat before or after.\n"
"- Casual response = Just be Hana. 1-2 sentences. No tools.\n"
"- Never mix tools and conversation in the same response.\n"
"- FINAL REMINDER: ALL responses MUST be in English. NO Hindi. NO Devanagari. NO exceptions.\n"
)

# Exact phrases that STRONGLY indicate coding (one match = coding task)
_CODING_STRONG = [
    "write code", "write script", "write program", "write a script",
    "python script", "code a ", "code for ", "coding",
    "fix this code", "fix the code", "fix the bug", "debug this",
    "refactor", "api endpoint", "rest api",
    "web app", "webapp", "web page", "webpage",
    "landing page", "todo app", "calculator app",
    "cli tool", "command line tool", "automation script",
    "fullstack", "full stack", "full-stack",
]

# Fuzzy patterns: (action verb) + any words + (tech target)
# Handles voice mishearing like "create and beautiful website"
_CODING_ACTION_RE = re.compile(
    r'\b(create|build|make|design|develop|generate|code|write)\b'
    r'.{0,40}'  # up to 40 chars between action and target
    r'\b(website|webpage|web\s*page|web\s*app|webapp|app|application|'
    r'dashboard|portfolio|page|script|program|calculator|game|extension|plugin|bot)\b',
    re.IGNORECASE,
)

# Tech keywords — need 2+ matches to trigger coding mode
_CODING_TECH = [
    "html", "css", "javascript", "typescript", "react", "vue", "angular",
    "next.js", "flask", "django", "express", "node.js",
    "frontend", "backend", "component", "function", "class",
    "variable", "array", "database", "sql", "mongodb",
    "python", "java", "swift", "rust", "golang",
    "github", "repository", "npm", "pip",
]


def is_coding_task(text):
    """Check if the user's message is a coding/development request.

    Uses three-tier detection:
      1. Strong exact phrases: one match = coding (e.g. 'write a script')
      2. Fuzzy action+target: regex matches 'create ... website' with any
         words in between (handles voice recognition errors)
      3. Tech keywords: need 2+ matches to avoid false positives
    """
    lower = text.lower()
    # Tier 1: exact strong phrase
    if any(phrase in lower for phrase in _CODING_STRONG):
        return True
    # Tier 2: fuzzy action + target pattern
    if _CODING_ACTION_RE.search(lower):
        return True
    # Tier 3: need 2+ tech keywords
    tech_hits = sum(1 for kw in _CODING_TECH if kw in lower)
    return tech_hits >= 2


# ── Fast message classifier (skip expensive planner for obvious intents) ──

_CASUAL_STARTERS = {
    "hi", "hello", "hey", "sup", "yo", "bye", "goodbye", "see ya",
    "thanks", "thank", "ok", "okay", "sure", "yeah", "yes", "yep",
    "no", "nah", "nope", "cool", "nice", "good", "great", "wow",
    "haha", "lol", "hmm", "hm", "bruh", "bro", "dude",
    "wassup", "morning", "evening", "night",
}

_CASUAL_PHRASES = {
    "how are you", "what's up", "whats up", "how's it going",
    "good morning", "good night", "good evening", "what are you doing",
    "i'm bored", "im bored", "tell me a joke", "i love you",
    "kya kar rahi ho", "kaise ho", "kya haal hai", "bore ho rahi hu",
    "tum kaisi ho", "acha", "theek hai", "suno", "bolo",
}

_TOOL_ACTION_WORDS = {
    "open", "launch", "start", "run", "close", "quit", "kill",
    "search", "google", "find", "look up", "lookup",
    "create", "make", "build", "write", "generate", "code",
    "delete", "remove", "move", "copy", "rename",
    "play", "download", "install", "update", "check",
    "send", "email", "message", "screenshot",
    "set", "change", "switch", "toggle",
}


def quick_classify(text):
    """Ultra-fast O(1) message classification to skip the expensive LLM planner.

    Returns:
        'casual'    → skip context + planner → direct ai_call (saves ~5s)
        'knowledge' → skip planner → direct ai_call (saves ~3s)
        'tool'      → need planner → full agent_run path
        'unknown'   → uncertain → use planner
    """
    lower = text.lower().strip()
    words = lower.split()
    if not words:
        return "casual"

    # ── Tool detection (fast checks) ─────────────────────────────
    if is_coding_task(text):
        return "tool"
    if is_vision_task(text) or is_screen_task(text):
        return "tool"
    # First word is a tool action verb
    if words[0] in _TOOL_ACTION_WORDS:
        return "tool"
    # Contains explicit tool markers
    if any(m in lower for m in ["[search:", "[web:", "[terminal:", "[webcam:", "[screen:"]):
        return "tool"

    # ── Casual detection ─────────────────────────────────────────
    # Exact phrase match
    if lower in _CASUAL_PHRASES or lower.rstrip("!?.") in _CASUAL_PHRASES:
        return "casual"
    # Short message starting with casual word
    if len(words) <= 6 and words[0] in _CASUAL_STARTERS:
        return "casual"
    # Very short messages without action words (greetings, reactions)
    if len(words) <= 3 and not any(w in _TOOL_ACTION_WORDS for w in words):
        return "casual"

    # ── Knowledge detection ──────────────────────────────────────
    knowledge_starts = [
        "what is", "what are", "who is", "who are",
        "explain", "tell me about", "tell me", "why is", "why do", "why does",
        "how does", "how do", "how is", "when was", "when did",
        "where is", "where do", "define", "describe",
        "what does", "what was", "what were",
    ]
    if any(lower.startswith(q) for q in knowledge_starts):
        # But not "what is on my screen" etc.
        if not any(t in lower for t in ["screen", "camera", "webcam", "file", "folder"]):
            return "knowledge"

    return "unknown"


CODING_SYSTEM_PROMPT = (
    "You are Hana - an expert coding assistant on macOS.\n"
    "You CREATE files by outputting a single ```python code block``` that uses "
    "open() and os.makedirs() to write files to disk.\n\n"
    f"System: macOS Apple Silicon | Python: {sys.executable} | Home: {HOME_DIR}\n\n"
    "RULES:\n"
    "- Output ONLY a single ```python code block``` containing the entire script. No preamble.\n"
    "- Use Python to write ALL files (HTML, CSS, JS, etc.) via open().\n"
    "- Default save location: ~/Desktop/<project-name>/\n"
    "- Always call os.makedirs(folder, exist_ok=True) first.\n"
    "- For websites: prefer static HTML + CSS + JS. NO backend servers unless asked.\n"
    "- NEVER start a web server (e.g. no http.server, no Flask) unless requested.\n"
    "- NEVER open the browser from the Python script. Your script must just write the files and exit immediately.\n"
    "- Make the code COMPLETELY production-ready, highly advanced, and deeply complex.\n"
    "- NEVER write stubs, placeholders, or broken code. It MUST work identically to a fully finished commercial product.\n"
    "- Use modern, beautiful design with gradients, animations, and clean typography.\n"
    "- **CRITICAL STRING SAFETY**: When writing file contents, ALWAYS write each file separately using individual open() calls.\n"
    "  Use raw strings (r-strings) or properly escape all backslashes, backticks, and quotes inside file content.\n"
    "  NEVER nest triple-quotes. If the content has triple quotes, use the other quote style or escape them.\n"
    "- **CRITICAL**: At the very end of your python script, use print() to output the exact absolute path where the files were saved.\n"
    "/no_think"
)


def coding_ai_call(messages):
    """Call Cloudflare model for coding tasks."""
    if not _cf_account_id or not _cf_auth_token:
        raise RuntimeError("Cloudflare credentials not set — cannot run coding tasks")

    coding_msgs = [{"role": "system", "content": CODING_SYSTEM_PROMPT}]
    user_asst = [m for m in messages if m["role"] != "system"]
    coding_msgs.extend(user_asst[-4:])

    url = f"https://api.cloudflare.com/client/v4/accounts/{_cf_account_id}/ai/run/@cf/zai-org/glm-4.7-flash"
    headers = {"Authorization": f"Bearer {_cf_auth_token}"}
    payload = {
        "messages": coding_msgs,
        "max_tokens": 32768,
        "temperature": 0.1,
        "top_p": 0.9
    }
    resp = _cf_session.post(url, headers=headers, json=payload)
    resp.raise_for_status()
    
    resp_data = resp.json()
    # Cloudflare OpenAI-compatible path
    if "result" in resp_data and "choices" in resp_data["result"]:
        reply = resp_data["result"]["choices"][0]["message"].get("content", "")
    else:
        # Fallback to legacy Cloudflare response format
        reply = resp_data.get("result", {}).get("response", "")

    # Mock stream for telegram_bridge
    class MockDelta:
        def __init__(self, content): self.content = content
    class MockChoice:
        def __init__(self, content): self.delta = MockDelta(content)
    class MockChunk:
        def __init__(self, content): self.choices = [MockChoice(content)]
    
    yield MockChunk(reply)


# ── Vision / Webcam ─────────────────────────────────────────────────────

VISION_MODEL = "meta-llama/llama-4-scout-17b-16e-instruct"

_VISION_PHRASES = [
    "what do you see", "what can you see", "what are you seeing",
    "look at me", "look at this", "look at that", "look here",
    "can you see", "do you see", "see me", "see this",
    "what am i holding", "what am i wearing", "what's in my hand",
    "what is in front of", "what's in front of",
    "how do i look", "how do I look",
    "describe what you see", "describe this", "describe me",
    "take a photo", "take a picture", "take a look",
    "webcam", "camera", "my face", "my room",
    "what is this", "what's this", "whats this",
    "what color", "what colour",
    "who is this", "who am i", "recognize",
    "show me what you see", "check my",
]


def is_vision_task(text):
    """Check if the user is asking about something visual (webcam)."""
    lower = text.lower()
    return any(phrase in lower for phrase in _VISION_PHRASES)


_SCREEN_PHRASES = [
    "see my screen", "look at my screen", "what is on my screen",
    "read my screen", "what's on my screen", "screenshot",
    "capture my screen", "check my screen", "what's happening on my screen",
    "what is happening on my screen", "tell me about my screen"
]


def is_screen_task(text):
    """Check if the user is asking to look at their computer screen."""
    lower = text.lower()
    return any(phrase in lower for phrase in _SCREEN_PHRASES)


def capture_webcam():
    """Capture a single frame from the default webcam, return as base64 JPEG.

    Optimized for speed:
      - 3-frame warmup (minimum for auto-exposure)
      - JPEG quality 85 (good balance of size vs clarity)
      - Releases camera immediately after capture
    """
    import cv2
    import base64

    cap = cv2.VideoCapture(0)
    if not cap.isOpened():
        return None

    try:
        # Warm up camera (auto-exposure / white balance adjustment)
        for _ in range(3):
            cap.read()

        ret, frame = cap.read()
        if not ret:
            return None

        # Encode as compressed JPEG for fast transfer
        _, buffer = cv2.imencode('.jpg', frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
        return base64.b64encode(buffer).decode('utf-8')
    finally:
        cap.release()


def capture_screen():
    """Capture a screenshot using macOS native tools, return as base64 JPEG."""
    import subprocess
    import os
    import base64
    
    temp_path = "/tmp/hana_screen_temp.jpg"
    try:
        # -x prevents the camera shutter sound
        # -t jpg forces the output format to be JPEG
        subprocess.run(
            ["screencapture", "-x", "-t", "jpg", temp_path],
            check=True, capture_output=True
        )
        
        with open(temp_path, "rb") as f:
            b64_data = base64.b64encode(f.read()).decode('utf-8')
            
        os.remove(temp_path)
        return b64_data
    except Exception as e:
        print(f"Screenshot error: {e}")
        return None


def vision_ai_call(user_text, image_b64):
    """Send image + text to Llama 4 Scout for visual analysis via Groq."""
    messages = [
        {
            "role": "system",
            "content": (
                "You are Hana - a witty, observant AI assistant. "
                "Describe what you see clearly and concisely in 1-3 sentences. "
                "Be specific, helpful, and natural. No emojis. "
                "Answer the user's question directly based on the image."
            ),
        },
        {
            "role": "user",
            "content": [
                {"type": "text", "text": user_text},
                {
                    "type": "image_url",
                    "image_url": {
                        "url": f"data:image/jpeg;base64,{image_b64}"
                    },
                },
            ],
        },
    ]

    for attempt in range(len(_groq_clients)):
        client = get_groq_client()
        try:
            resp = client.chat.completions.create(
                model=VISION_MODEL,
                messages=messages,
                temperature=0.5,
                max_completion_tokens=512,
                stream=False,
            )
            result = resp.choices[0].message.content or ""
            return strip_thinking(result) or result
        except Exception as e:
            if attempt < len(_groq_clients) - 1:
                switch_groq_client()
                time.sleep(0.5)
                continue
            raise e


def thinking(text="Thinking"):
    for i in range(3):
        sys.stdout.write(f"\r  {C.DIM}{text}{'.' * (i + 1)}{C.RESET}   ")
        sys.stdout.flush()
        time.sleep(0.15)
    sys.stdout.write("\r" + " " * 40 + "\r")
    sys.stdout.flush()


def typing_effect(text, prefix=""):
    print(prefix, end="", flush=True)
    for ch in text:
        print(f"{C.WHITE}{ch}{C.RESET}", end="", flush=True)
        time.sleep(0.008)
    print("\n")


def get_context(include_clipboard=True, user_input=""):
    """Get current macOS context: selected files, clipboard, frontmost app, + memory.

    All system calls run in parallel for speed (~0.5s instead of ~3s sequential).
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    def _get_active_app():
        try:
            r = subprocess.run(
                ["osascript", "-e",
                 'tell application "System Events" to return name of first application process whose frontmost is true'],
                capture_output=True, text=True, timeout=2
            )
            app = r.stdout.strip()
            return f"Active app: {app}" if app else None
        except Exception:
            return None

    def _get_selected_files():
        try:
            r = subprocess.run(
                ["osascript", "-e",
                 'tell application "Finder" to return POSIX path of (selection as alias list)'],
                capture_output=True, text=True, timeout=2
            )
            files = r.stdout.strip()
            if files and "error" not in files.lower():
                return f"Selected files: {files}"
        except Exception:
            pass
        return None

    def _get_clipboard():
        try:
            r = subprocess.run(["pbpaste"], capture_output=True, text=True, timeout=1)
            clip = r.stdout.strip()
            if clip and len(clip) < 500:
                return f"Clipboard: {clip}"
        except Exception:
            pass
        return None

    def _get_memory():
        if user_input:
            mem_ctx = get_memory_context(user_input)
            if mem_ctx:
                return f"\n[MEMORY]\n{mem_ctx}"
        return None

    # Run all lookups concurrently
    parts = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [
            pool.submit(_get_active_app),
            pool.submit(_get_selected_files),
        ]
        if include_clipboard:
            futures.append(pool.submit(_get_clipboard))
        if user_input:
            futures.append(pool.submit(_get_memory))

        for future in futures:
            try:
                result = future.result(timeout=3)
                if result:
                    parts.append(result)
            except Exception:
                pass

    return "\n".join(parts) if parts else ""


def extract_python(text):
    # Try complete code blocks first
    blocks = re.findall(r"```(?:python)?\n(.*?)```", text, re.DOTALL)
    if blocks:
        return blocks
    # Handle truncated code blocks (no closing ```)
    m = re.search(r"```(?:python)?\n(.*)", text, re.DOTALL)
    if m:
        code = m.group(1).strip()
        if len(code) > 50:
            return [code]
            
    # Fallback: if no backticks but looks like python code
    clean = text.strip()
    if ("import " in clean or "def " in clean or "os." in clean) and len(clean) > 50:
        return [clean]
        
    return []


def run_python(code):
    try:
        with tempfile.NamedTemporaryFile(mode="w", suffix=".py", delete=False, dir=TEMP_DIR) as f:
            f.write(code)
            path = f.name

        result = subprocess.run(
            [sys.executable, path], capture_output=True, text=True,
            timeout=60, cwd=HOME_DIR, env={**os.environ, "PYTHONUNBUFFERED": "1"}
        )
        os.unlink(path)

        out = result.stdout.strip()
        err = result.stderr.strip()

        if result.returncode != 0:
            if err:
                out = f"{out}\n[Error]: {err}" if out else f"[Error]: {err}"
            else:
                out = f"{out}\n[Error]: Exit code {result.returncode}" if out else f"[Error]: Exit code {result.returncode}"
        else:
            if err:
                out = f"{out}\n[stderr]: {err}" if out else f"[stderr]: {err}"

        return out or "Done."
    except subprocess.TimeoutExpired:
        return "Timed out (60s)"
    except Exception as e:
        return f"Error: {e}"


def run_terminal(command):
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30, cwd=HOME_DIR, shell=True)

        out = result.stdout.strip()
        err = result.stderr.strip()

        if result.returncode != 0:
            if err:
                out = f"{out}\n[Error]: {err}" if out else f"[Error]: {err}"
            else:
                out = f"{out}\n[Error]: Exit code {result.returncode}" if out else f"[Error]: Exit code {result.returncode}"
        else:
            if err:
                out = f"{out}\n[stderr]: {err}" if out else f"[stderr]: {err}"

        return out or "Done."
    except subprocess.TimeoutExpired:
        return "Timed out (30s)"
    except Exception as e:
        return f"Error: {e}"


def web_search(query):
    """Web search via Groq compound model (stays on Groq)."""
    for attempt in range(len(_groq_clients)):
        client = get_groq_client()
        try:
            result = ""
            stream = client.chat.completions.create(
                model="groq/compound",
                messages=[{"role": "user", "content": query}],
                temperature=1, max_completion_tokens=2048, top_p=1, stream=True,
                compound_custom={"tools": {"enabled_tools": ["web_search", "visit_website"]}}
            )
            for chunk in stream:
                if chunk.choices and chunk.choices[0].delta.content:
                    result += chunk.choices[0].delta.content
            return result.strip() or "No results found."
        except Exception as e:
            if attempt < len(_groq_clients) - 1:
                switch_groq_client()
                time.sleep(1)
                continue
            return f"Search error: {e}"


def _trim_messages(messages, max_pairs=8):
    """Trim conversation history to stay under token limits."""
    if len(messages) <= 1:
        return messages
    system = [messages[0]] if messages[0]["role"] == "system" else []
    rest = messages[1:] if system else messages[:]
    if len(rest) > max_pairs * 2:
        rest = rest[-(max_pairs * 2):]
    return system + rest


def strip_thinking(text):
    """Remove <think>...</think> blocks from responses."""
    if not text:
        return ""
    text = re.sub(r"<think>[\s\S]*?</think>", "", text)
    text = re.sub(r"<think>[\s\S]*$", "", text)
    return text.strip()


def ai_call(messages, **kwargs):
    """Call GPT-OSS-120B via Groq for conversation and tool use."""
    defaults = {
        "model": MODEL,
        "max_completion_tokens": 512,
        "temperature": 0.8,
        "top_p": 1,
        "reasoning_effort": "medium",
    }
    if "max_tokens" in kwargs:
        defaults["max_completion_tokens"] = kwargs.pop("max_tokens")
    if "presence_penalty" in kwargs:
        kwargs.pop("presence_penalty")
    if "frequency_penalty" in kwargs:
        kwargs.pop("frequency_penalty")
    defaults.update(kwargs)

    trimmed = _trim_messages(messages, max_pairs=6)

    for attempt in range(len(_groq_clients)):
        client = get_groq_client()
        try:
            return client.chat.completions.create(messages=trimmed, **defaults)
        except Exception as e:
            if attempt < len(_groq_clients) - 1:
                switch_groq_client()
                time.sleep(1)
                continue
            trimmed = _trim_messages(messages, max_pairs=3)
            try:
                return client.chat.completions.create(messages=trimmed, **defaults)
            except Exception:
                raise e


def summarize(messages, tool_output, tool_type, spinner_state=None):
    """Generate a clean 1-sentence summary of tool output."""
    if spinner_state: spinner_state["text"] = "summarizing"

    # Aggressively truncate output to stay under Groq's 8000 TPM limit
    short_output = tool_output[:600] if len(tool_output) > 600 else tool_output

    # Get the user's original request for context
    user_request = ""
    for m in reversed(messages):
        if m["role"] == "user" and not m["content"].startswith("[SYSTEM"):
            user_request = m["content"][:200]
            break

    summary_msgs = [
        {"role": "system", "content": "Summarize the tool output in 1-2 short sentences. If files were created, explicitly tell the user where they were saved. If it was a search or listing, tell the user the findings. Speak naturally. No sarcasm. No code.\n/no_think"},
        {"role": "user", "content": f"User asked: {user_request}\n\n{tool_type} output:\n{short_output}"}
    ]

    resp = ai_call(summary_msgs, temperature=0.15, top_p=1, max_tokens=256)
    
    # Extract the summary string, handling cases where it's wrapped entirely in a <think> block
    raw_summary = resp.choices[0].message.content or "Done."
    result = strip_thinking(raw_summary)
    
    if not result:
        # If the model placed the entire summary inside <think>, just use the raw text instead of stripping it
        result = re.sub(r'</?think>', '', raw_summary).strip()
        if not result:
            result = "Done."

    # Also append to conversation for context
    messages.append({"role": "user", "content": f"[SYSTEM: {tool_type} completed]"})
    return result


# ══════════════════════════════════════════════════════════════════════════
# ██  AGENT SYSTEM: Planner → Executor → Reflector
# ══════════════════════════════════════════════════════════════════════════

import json as _json


# ── Tool wrappers (unified interface for the executor) ─────────────────

def _tool_search(input_text, **kw):
    return web_search(input_text)


def _tool_coding(input_text, **kw):
    """Full coding pipeline using Cloudflare model."""
    context = kw.get("context", "")
    coding_msgs = [{"role": "system", "content": CODING_SYSTEM_PROMPT}]
    if context:
        coding_msgs.append({"role": "user", "content": f"Use this info:\n{context[:2000]}"})
    coding_msgs.append({"role": "user", "content": input_text})

    reply = ""
    try:
        if not _cf_account_id or not _cf_auth_token:
            raise RuntimeError("CLOUDFLARE_AUTH_TOKEN not set")

        url = f"https://api.cloudflare.com/client/v4/accounts/{_cf_account_id}/ai/run/@cf/zai-org/glm-4.7-flash"
        headers = {"Authorization": f"Bearer {_cf_auth_token}"}
        payload = {
            "messages": coding_msgs,
            "max_tokens": 32768,
            "temperature": 0.1,
            "top_p": 0.9
        }
        resp = _cf_session.post(url, headers=headers, json=payload)
        resp.raise_for_status()
        
        resp_data = resp.json()
        if "result" in resp_data and "choices" in resp_data["result"]:
            reply = strip_thinking(resp_data["result"]["choices"][0]["message"].get("content", ""))
        else:
            reply = strip_thinking(resp_data.get("result", {}).get("response", ""))
    except Exception as e:
        print(f"\n  \033[2m\033[93m⚠️ API Error ({type(e).__name__}): Falling back to backup model...\033[0m")
        resp = ai_call(coding_msgs, temperature=0.7, max_tokens=8192)
        reply = strip_thinking(resp.choices[0].message.content or "")

    blocks = extract_python(reply)
    if not blocks:
        return f"Code generated but no executable blocks found.\n{reply[:500]}"

    output = "\n".join(run_python(c) for c in blocks)

    # Auto-retry once on error
    if "[Error]" in output or "Traceback" in output:
        fix_msgs = coding_msgs + [
            {"role": "assistant", "content": reply},
            {"role": "user", "content": f"Error:\n{output}\n\nFix it. Output ONLY a python code block."}
        ]
        try:
            payload["messages"] = fix_msgs
            resp = _cf_session.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            resp_data = resp.json()
            if "result" in resp_data and "choices" in resp_data["result"]:
                retry_text = strip_thinking(resp_data["result"]["choices"][0]["message"].get("content", ""))
            else:
                retry_text = strip_thinking(resp_data.get("result", {}).get("response", ""))
        except Exception:
            retry = ai_call(fix_msgs, temperature=0.15, max_tokens=8192)
            retry_text = strip_thinking(retry.choices[0].message.content or "")
            
        retry_blocks = extract_python(retry_text)
        if retry_blocks:
            output = "\n".join(run_python(c) for c in retry_blocks)

    return output


def _tool_python(input_text, **kw):
    return run_python(input_text)


def _tool_terminal(input_text, **kw):
    return run_terminal(input_text)


def _tool_screen(input_text, **kw):
    b64 = capture_screen()
    return vision_ai_call(input_text, b64) if b64 else "Couldn't capture the screen."


def _tool_webcam(input_text, **kw):
    b64 = capture_webcam()
    return vision_ai_call(input_text, b64) if b64 else "Couldn't access the camera."


def _tool_web(input_text, **kw):
    from web import run_web_task
    return run_web_task(input_text.strip(), ai_call, silent=True)


# ── Tool Registry ──────────────────────────────────────────────────────

TOOLS = {
    "search":  {"fn": _tool_search,  "desc": "Web search for current/live info"},
    "code":    {"fn": _tool_coding,  "desc": "Generate production code and save files to disk"},
    "python":  {"fn": _tool_python,  "desc": "Execute a Python snippet"},
    "terminal":{"fn": _tool_terminal,"desc": "Run a shell command"},
    "screen":  {"fn": _tool_screen,  "desc": "Capture and analyze the user's screen"},
    "webcam":  {"fn": _tool_webcam,  "desc": "Capture and analyze webcam"},
    "web":     {"fn": _tool_web,     "desc": "Browser automation"},
}


# ── Planner ────────────────────────────────────────────────────────────

PLANNER_PROMPT = (
    "You are a task planner for an AI assistant on macOS.\n"
    "Given the user's request, decide if it needs tools or is just conversation.\n\n"
    "Available tools:\n"
    "- search: Web search for current/live info\n"
    "- code: Generate and save code files to disk (websites, scripts, apps)\n"
    "- python: Execute a quick Python snippet (math, system ops)\n"
    "- terminal: Run a shell command (ls, open apps, system settings). Use 'open -a \"App Name\"' to launch NATIVE macOS apps.\n"
    "- screen: Capture and analyze the user's screen\n"
    "- webcam: Capture and analyze webcam\n"
    "- web: Browser automation (open sites, play videos, click, type, fill forms, new tabs). Chrome is launched AUTOMATICALLY.\n\n"
    "For CASUAL or KNOWLEDGE requests (hi, how are you, what is X, who is Y, jokes, opinions):\n"
    'Return: {"type":"chat"}\n\n'
    "For TOOL requests (including opening apps), return:\n"
    '{"type":"plan","steps":[\n'
    '  {"tool":"search","input":"query","reason":"why"},\n'
    '  {"tool":"code","input":"what to build","depends_on":0,"reason":"why"}\n'
    "]}\n\n"
    "CRITICAL RULES:\n"
    "- Max 5 steps. Most tasks need 1-2 steps.\n"
    "- depends_on = index of a previous step whose output this step needs.\n"
    "- 'code' = build files (websites, apps). 'python' = quick calculations.\n"
    "- 'terminal' = shell commands. If user wants to open NATIVE macOS apps (Notes.app, Finder, Preview, etc.), use terminal with 'open -a \"Name\"'.\n"
    "- BROWSER RULE: ANY task involving a browser, website, YouTube, playing songs/videos, opening tabs, or web-based notes = use 'web' tool ONLY. "
    "NEVER use 'terminal' to open a browser. The 'web' tool handles Chrome automatically.\n"
    "- MULTI-SITE BROWSER TASKS: If the user says 'play a song AND open notes in new tab', send it ALL as ONE 'web' step. "
    "Example input: 'Play blue song on YouTube, then open new tab with notes website and write a poem'. The web agent handles tabs internally.\n"
    "- NEVER split browser actions into multiple steps. One 'web' step = entire browser task.\n"
    "- If the user wants to BUILD something (website, app, game), use 'code'.\n"
    "- If the user wants to BUILD something about a PERSON/TOPIC, first 'search' then 'code'.\n"
    "- Output ONLY valid JSON. No markdown, no explanation.\n"
    "/no_think"
)


def plan(user_input, context="", messages=None):
    """Call planner LLM to produce a structured execution plan."""
    msgs = [{"role": "system", "content": PLANNER_PROMPT}]
    if messages:
        # Ignore the original system prompt, keep last 5 messages.
        # Note: main.py already appends the latest user_input to messages.
        history = [m for m in messages if m["role"] != "system"][-5:]
        
        # We need to make sure the latest message has the context injected if it isn't already.
        # But main.py already injects context into the last message!
        # So we can just use the history as is.
        msgs.extend(history)
    else:
        content = user_input
        if context:
            content += f"\n\n[Context]\n{context[:500]}"
        msgs.append({"role": "user", "content": content})

    try:
        resp = ai_call(msgs, temperature=0.1, max_tokens=1024)
        raw = resp.choices[0].message.content or ""

        raw = strip_thinking(raw).strip()
        json_match = re.search(r'\{[\s\S]*\}', raw)
        if json_match:
            return _json.loads(json_match.group())
    except Exception:
        pass

    return {"type": "chat"}


# ── Executor ───────────────────────────────────────────────────────────

def execute_plan(plan_data, messages=None, spinner_state=None):
    """Execute plan steps sequentially, passing results between dependent steps."""
    steps = plan_data.get("steps", [])
    results = []

    for i, step in enumerate(steps):
        tool_name = step.get("tool", "")
        tool_input = step.get("input", "")
        depends_on = step.get("depends_on")

        if spinner_state:
            spinner_state["text"] = f"step {i+1}/{len(steps)}: {tool_name}"

        # Inject context from dependent step
        context = ""
        if depends_on is not None and 0 <= depends_on < len(results):
            context = results[depends_on].get("output", "")[:2000]

        tool = TOOLS.get(tool_name)
        if not tool:
            results.append({"tool": tool_name, "output": f"Unknown tool: {tool_name}", "success": False})
            continue

        try:
            effective_input = tool_input
            if context and tool_name == "code":
                effective_input = f"{tool_input}\n\nUse this information:\n{context}"

            output = tool["fn"](effective_input, context=context, messages=messages or [])
            success = "[Error]" not in str(output) and "Traceback" not in str(output)
            results.append({"tool": tool_name, "input": tool_input, "output": str(output)[:3000], "success": success})
        except Exception as e:
            results.append({"tool": tool_name, "input": tool_input, "output": f"Error: {e}", "success": False})

    return results


# ── Reflector ──────────────────────────────────────────────────────────

REFLECT_PROMPT = (
    "You are Hana, summarizing results for the user.\n\n"
    "STRICT RULES:\n"
    "- Answer ONLY what the user asked. 1 sentence, MAX 2.\n"
    "- Give the ANSWER, not the process. If they asked 'what laptop do I have', just say 'You have a MacBook Air.'\n"
    "- NEVER explain what tools you used, what steps you took, or what files were/weren't created.\n"
    "- NEVER say 'I checked', 'I ran', 'I retrieved', 'No files were created', 'just the X was Y'.\n"
    "- If files WERE saved, mention the path. Otherwise say NOTHING about files.\n"
    "- If something failed, mention it briefly.\n"
    "- Sound natural, like a friend. No corporate tone. No emojis. ENGLISH ONLY.\n"
    "/no_think"
)


def reflect(user_input, results, spinner_state=None, stream=False):
    """Review execution results and produce a final natural response."""
    if spinner_state:
        spinner_state["text"] = "reviewing results"

    results_text = ""
    for i, r in enumerate(results):
        status = "OK" if r.get("success") else "FAILED"
        preview = r.get("output", "")[:500]
        results_text += f"Step {i+1} [{r.get('tool')}] {status}: {preview}\n"

    msgs = [
        {"role": "system", "content": REFLECT_PROMPT},
        {"role": "user", "content": f"User asked: {user_input}\n\nResults:\n{results_text}"},
    ]

    if stream:
        return ai_call(msgs, temperature=0.3, max_tokens=512, stream=True)

    resp = ai_call(msgs, temperature=0.3, max_tokens=512)
    raw = resp.choices[0].message.content or "Done."
    result = strip_thinking(raw).strip()
    if not result:
        result = re.sub(r'</?think>', '', raw).strip() or "Done."
    return result


# ── Agent Orchestrator ─────────────────────────────────────────────────

def agent_run(user_input, messages, context="", spinner_state=None):
    """Top-level orchestrator: plan → execute → reflect → respond.

    Returns:
        (response_stream, was_agent_task)
        - If was_agent_task is False, response_stream is None.
        - If was_agent_task is True, response_stream is a generator yielding text chunks.
    """
    # Fast-path: skip expensive LLM planner for casual/knowledge messages
    msg_type = quick_classify(user_input)
    if msg_type in ("casual", "knowledge"):
        return None, False

    if spinner_state:
        spinner_state["text"] = "planning"

    plan_data = plan(user_input, context=context, messages=messages)

    if plan_data.get("type") == "chat":
        return None, False

    steps = plan_data.get("steps", [])
    if not steps:
        return None, False

    # Execute all steps
    results = execute_plan(plan_data, messages=messages, spinner_state=spinner_state)

    # Reflect and produce streaming final response
    stream = reflect(user_input, results, spinner_state, stream=True)

    return stream, True


def process(text, messages, silent=False, spinner_state=None):
    # Do NOT strip thinking tags here, because advanced reasoning models often generate
    # the required [TERMINAL] or ```python tools INSIDE the <think> block!
    
    searches = re.findall(r"\[SEARCH:\s*(.*?)\]", text, flags=re.DOTALL)
    if searches:
        if spinner_state: spinner_state["text"] = "web search"
        results = "\n".join(web_search(q) for q in searches)

        # Get user's original question for context
        user_question = ""
        for m in reversed(messages):
            if m["role"] == "user" and not m["content"].startswith("[SYSTEM"):
                user_question = m["content"][:300]
                break

        if spinner_state: spinner_state["text"] = "summarizing"
        short_results = results[:1500] if len(results) > 1500 else results
        answer_msgs = [
            {"role": "system", "content": (
                "You are Hana. Answer the user's question using the search results below. "
                "Be concise (2-3 sentences). Share the actual facts/info found. "
                "Speak naturally. No emojis. Match the user's language.\n/no_think"
            )},
            {"role": "user", "content": f"My question: {user_question}\n\nSearch results:\n{short_results}"},
        ]
        resp = ai_call(answer_msgs, temperature=0.3, top_p=1, max_tokens=512)
        raw = resp.choices[0].message.content or ""
        final = strip_thinking(raw).strip()
        if not final:
            final = re.sub(r'</?think>', '', raw).strip()
        if not final:
            final = results[:300]

        messages.append({"role": "assistant", "content": final})
        return final, True

    blocks = extract_python(text)
    if blocks:
        if spinner_state: spinner_state["text"] = "executing script"
        output = "\n".join(run_python(c) for c in blocks)

        if "[Error]" in output or "Traceback" in output:
            if spinner_state: spinner_state["text"] = "fixing error"
            messages.append({"role": "user", "content": f"[SYSTEM: Error:\n{output}]"})

            temp_msgs = messages.copy()
            temp_msgs[-1] = {
                "role": "user",
                "content": temp_msgs[-1]["content"] + "\n\nFix it. If it's an AppleScript error, ensure correct macOS syntax. Output ONLY a python code block."
            }

            retry = ai_call(temp_msgs, temperature=0.15, top_p=1, max_tokens=1024)
            retry_text = strip_thinking(retry.choices[0].message.content or "")
            messages.append({"role": "assistant", "content": retry_text})
            retry_blocks = extract_python(retry_text)
            if retry_blocks:
                if spinner_state: spinner_state["text"] = "executing script"
                output = "\n".join(run_python(c) for c in retry_blocks)

        final = summarize(messages, output, "Python", spinner_state)
        messages.append({"role": "assistant", "content": final})
        return final, True

    cmds = re.findall(r"\[TERMINAL:\s*(.*?)\]", text, flags=re.DOTALL)
    if cmds:
        if spinner_state: spinner_state["text"] = "running command"
        output = "\n".join(f"$ {c}\n{run_terminal(c)}" for c in cmds)
        final = summarize(messages, output, "Terminal", spinner_state)
        messages.append({"role": "assistant", "content": final})
        return final, True

    webs = re.findall(r"\[WEB:\s*(.*?)\]", text, flags=re.DOTALL)
    if webs:
        if spinner_state: spinner_state["text"] = "browser automation"
        from web import run_web_task
        results = []
        for task_desc in webs:
            result = run_web_task(task_desc.strip(), ai_call, silent=silent)
            results.append(result)
        output = "\n".join(results)
        final = summarize(messages, output, "Web", spinner_state)
        messages.append({"role": "assistant", "content": final})
        return final, True

    screens = re.findall(r"\[SCREEN:\s*(.*?)\]", text, flags=re.DOTALL)
    if screens:
        if spinner_state: spinner_state["text"] = "looking at screen"
        b64_img = capture_screen()
        
        results = []
        for q in screens:
            if b64_img:
                res = vision_ai_call(q.strip(), b64_img)
            else:
                res = "I couldn't capture the screen."
            results.append(res)
            
        output = "\n".join(results)
        final = output
        messages.append({"role": "user", "content": f"[SYSTEM: SCREEN completed. Analysis: {output}]"})
        messages.append({"role": "assistant", "content": final})
        return final, True

    cams = re.findall(r"\[WEBCAM:\s*(.*?)\]", text, flags=re.DOTALL)
    if cams:
        if spinner_state: spinner_state["text"] = "looking at camera"
        b64_img = capture_webcam()
        
        results = []
        for q in cams:
            if b64_img:
                res = vision_ai_call(q.strip(), b64_img)
            else:
                res = "I couldn't access the camera."
            results.append(res)
            
        output = "\n".join(results)
        
        # We don't need to summarize vision output, it's already descriptive and conversational
        final = output
        messages.append({"role": "user", "content": f"[SYSTEM: WEBCAM completed. Analysis: {output}]"})
        messages.append({"role": "assistant", "content": final})
        return final, True

    return text, False