import os
os.environ["QT_LOGGING_RULES"] = "qt.text.font.db=false"

os.environ["OBJC_DISABLE_INITIALIZE_FORK_SAFETY"] = "YES"
import sys
import warnings
import logging
os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ["TOKENIZERS_PARALLELISM"] = "false"
os.environ["TRANSFORMERS_NO_ADVISORY_WARNINGS"] = "1"
os.environ["USE_TF"] = "0"
os.environ.setdefault("PYTORCH_ENABLE_MPS_FALLBACK", "1")
os.environ["NODE_OPTIONS"] = "--no-deprecation"

warnings.filterwarnings("ignore")
for name in [
    "httpx", "httpcore", "telegram", "telegram.ext",
    "huggingface_hub", "huggingface_hub.utils._http",    "transformers", "torch", "urllib3", "asyncio",
    "phonemizer",
]:
    logger = logging.getLogger(name)
    logger.setLevel(logging.CRITICAL)
    logger.handlers = []
    logger.propagate = False
logging.basicConfig(level=logging.CRITICAL)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import time
import re as _re
import threading
import queue as _queue

import brain
import speech
import listen
from telegram_bridge import start_telegram_bot



from PyQt6.QtWidgets import QApplication
from PyQt6.QtCore import QObject, pyqtSignal, QTimer


class _GUIBridge(QObject):
    """Thread-safe bridge between CLI loop and PyQt GUI widgets."""
    state_changed = pyqtSignal(str, str)     
    user_text_signal = pyqtSignal(str)     
    response_signal = pyqtSignal(str)        
    stream_signal = pyqtSignal(str)           
    show_spotlight = pyqtSignal()             

    def __init__(self):
        super().__init__()
        self.current_state = "idle"


_bridge = None          
_gui = None             
_input_queue = _queue.Queue()  
_listening_active = True       
_speech_enabled = True         # False = text-only mode (no TTS)
_busy = threading.Event()    
_skip_event = threading.Event()  # Set to abort current task
_busy_cleared_at = 0.0        


def _emit_state(state, text=""):
    """Thread-safe state emission to GUI."""
    if _bridge:
        _bridge.current_state = state
        _bridge.state_changed.emit(state, text)



def _c(code):
    return f"\033[38;5;{code}m"

RST  = "\033[0m"
BLD  = "\033[1m"
DIM  = "\033[2m"
ITAL = "\033[3m"

P1 = _c(141)  
P2 = _c(177)  
P3 = _c(213)  
C1 = _c(81)   
C2 = _c(117)  
G1 = _c(114)  
W  = _c(255)  
GY = _c(245)  
DG = _c(240)  
RD = _c(196)  
GN = _c(82)   
YL = _c(220)  



def print_banner():
    os.system("clear" if os.name != "nt" else "cls")
    has_tg = bool(os.getenv("TELEGRAM_BOT_TOKEN"))
    tg_status = f"{GN}● online{RST}" if has_tg else f"{DG}● offline{RST}"

    print(f"""
  {DG}╭{'─' * 50}╮{RST}
  {DG}│{RST}                                                  {DG}│{RST}
  {DG}│{RST}     {P1}{BLD}██╗  ██╗ █████╗ ███╗   ██╗ █████╗{RST}      {DG}│{RST}
  {DG}│{RST}     {P2}{BLD}██║  ██║██╔══██╗████╗  ██║██╔══██╗{RST}      {DG}│{RST}
  {DG}│{RST}     {P3}{BLD}███████║███████║██╔██╗ ██║███████║{RST}      {DG}│{RST}
  {DG}│{RST}     {C1}{BLD}██╔══██║██╔══██║██║╚██╗██║██╔══██║{RST}      {DG}│{RST}
  {DG}│{RST}     {C2}{BLD}██║  ██║██║  ██║██║ ╚████║██║  ██║{RST}      {DG}│{RST}
  {DG}│{RST}     {G1}{BLD}╚═╝  ╚═╝╚═╝  ╚═╝╚═╝  ╚═══╝╚═╝  ╚═╝{RST}      {DG}│{RST}
  {DG}│{RST}                                                  {DG}│{RST}
  {DG}│{RST}          {GY}speech-to-speech assistant{RST}              {DG}│{RST}
  {DG}│{RST}                                                  {DG}│{RST}
  {DG}╰{'─' * 50}╯{RST}

  {DG}  ◆{RST} {GY}model{RST}    {W}GPT-OSS-120B{RST}     {DG}◆{RST} {GY}voice{RST}  {W}Chatterbox Turbo{RST}
  {DG}  ◆{RST} {GY}telegram{RST} {tg_status}       {DG}◆{RST} {GY}mode{RST}   {W}voice + gui{RST}

  {DG}{'─' * 54}{RST}
  {DG}  ↳ speak naturally · {W}Ctrl+K{RST}{DG} for text · say {W}"clear"{RST}{DG} to reset · {W}"quit"{RST}{DG} to exit{RST}
""")



_status_lock = threading.Lock()

def _set_status(icon, color, text):
    """Update the persistent status line at the bottom of the terminal."""
    with _status_lock:
        sys.stdout.write(f"\r  {color}{icon}{RST} {GY}{text.ljust(45)}{RST}")
        sys.stdout.flush()


def _clear_status():
    with _status_lock:
        sys.stdout.write("\r" + " " * 55 + "\r")
        sys.stdout.flush()


_last_gui_state = None

def _spinner(state, stop_event):
    global _last_gui_state
    frames = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
    i = 0
    while not stop_event.is_set():
        frame = frames[i % len(frames)]
        _set_status(frame, P2, state["text"])

        # Emit state to GUI (only when text changes)
        current_text = state["text"]
        if _bridge and current_text != _last_gui_state:
            _last_gui_state = current_text
            if "speaking" in current_text.lower():
                _emit_state("speaking", current_text.capitalize())
            else:
                _emit_state("processing", current_text.capitalize())

        i += 1
        time.sleep(0.06)
    _clear_status()



def fast_type(text, prefix=""):
    print(prefix, end="", flush=True)
    i = 0
    while i < len(text):
        chunk = text[i:i + 2]
        sys.stdout.write(f"{W}{chunk}{RST}")
        sys.stdout.flush()
        i += 2
        time.sleep(0.005)
    sys.stdout.write(f"{RST}\n")
    sys.stdout.flush()



HANA_PREFIX = f"\n  {P3}{BLD}hana{RST} {DG}›{RST}  "
YOU_PREFIX  = f"\n  {C1}{BLD}you{RST}  {DG}›{RST}  "

# Emotion tags that Chatterbox vocalizes but shouldn't appear in terminal/GUI
_EMOTION_TAG_RE = _re.compile(r'\[(?:laugh|chuckle|sigh|gasp|groan|cough|clear throat|sniff|shush)\]\s*', _re.IGNORECASE)

def _strip_emotion_tags(text):
    """Remove [laugh], [sigh], etc. from display text."""
    return _EMOTION_TAG_RE.sub('', text).strip()



def process_input(user_input, messages):
    global _busy_cleared_at
    if not user_input:
        return ""

    _busy.set()  # Block voice listener during processing

    # Emit user text to GUI
    _emit_state("processing", "Thinking...")
    if _bridge:
        _bridge.user_text_signal.emit(user_input)

    display_text = ""

    # Fast-path: skip expensive context retrieval for casual messages
    # but always include identity facts so Hana knows who she's talking to
    msg_type = brain.quick_classify(user_input)
    if msg_type == "casual":
        # Lightweight: identity facts only, skip AppleScript + semantic search
        ctx = brain.get_identity_context()
    else:
        ctx = brain.get_context(user_input=user_input)
        if ctx and len(ctx) > 15000:
            ctx = ctx[:15000] + "\n...(context truncated for rate limits)..."

    if ctx:
        full_input = f"{user_input}\n\n[CONTEXT]\n{ctx}"
    else:
        full_input = user_input

    messages.append({"role": "user", "content": full_input})

    if len(messages) > 9:
        messages[:] = [messages[0]] + messages[-8:]

    spinner_state = {"text": "planning"}

    stop_spin = threading.Event()
    spin_t = threading.Thread(target=_spinner, args=(spinner_state, stop_spin), daemon=True)
    spin_t.start()

    try:
        # ── AGENT PATH: planner decides if tools are needed ─────────
        stream, was_agent = brain.agent_run(
            user_input, messages, context=ctx or "", spinner_state=spinner_state
        )

        if not was_agent:
            # ── CHAT PATH: stream from LLM with real-time TTS ──────
            spinner_state["text"] = "thinking"
            stream = brain.ai_call(messages, stream=True)

        reply = ""
        # If it's the agent path, the reflector only outputs natural text (no tools)
        is_tool = False if was_agent else None

        state = {"prefix_printed": False}
        spoken_set = set()

        def _on_audio_ready(sentence):
            if sentence in spoken_set:
                return
            spoken_set.add(sentence)
            if not state["prefix_printed"]:
                stop_spin.set()
                spin_t.join()
                sys.stdout.write(HANA_PREFIX)
                sys.stdout.flush()
                state["prefix_printed"] = True
            t = threading.Thread(target=fast_type, args=(_strip_emotion_tags(sentence) + " ", ""), daemon=True)
            t.start()

        # Only use TTS if speech is enabled
        if _speech_enabled:
            streamer = speech.SpeechStream(on_audio_ready=_on_audio_ready)
            streamer.start()
        else:
            streamer = None
        sentence_buf = ""

        _skip_event.clear()  # Reset skip flag

        for chunk in stream:
            # Check for skip signal
            if _skip_event.is_set():
                break

            if chunk.choices and chunk.choices[0].delta.content:
                c = chunk.choices[0].delta.content
                reply += c

                if is_tool is None:
                    clean_reply = brain.strip_thinking(reply).strip()
                    if len(clean_reply) > 0:
                        first_char = clean_reply[0]
                        if first_char == "`":
                            is_tool = True
                        elif first_char == "<":
                            if not reply.strip().startswith("<think"):
                                is_tool = True
                        elif first_char == "[":
                            _emotion_tags = {
                                "laugh", "chuckle", "sigh", "gasp", "groan",
                                "cough", "clear throat", "sniff", "shush",
                            }
                            bracket_end = clean_reply.find("]")
                            if bracket_end > 0:
                                tag_content = clean_reply[1:bracket_end].lower().strip()
                                is_tool = tag_content not in _emotion_tags
                        else:
                            is_tool = False

                if is_tool is False:
                    if _bridge:
                        _bridge.stream_signal.emit(brain.strip_thinking(reply))
                    if not sentence_buf and clean_reply if is_tool is None else reply:
                        sentence_buf = clean_reply if is_tool is None else reply
                    else:
                        sentence_buf += c

                    is_punctuation = any(sentence_buf.endswith(p) for p in [". ", "! ", "? ", "। ", "\n"])
                    is_first_comma = any(sentence_buf.endswith(p) for p in [", ", "، "]) and len(sentence_buf) > 10 and streamer and not hasattr(streamer, '_fed_first')

                    if is_punctuation or is_first_comma:
                        if is_first_comma and streamer:
                            streamer._fed_first = True
                        clean_sentence = sentence_buf.strip()
                        if clean_sentence:
                            spinner_state["text"] = "speaking" if _speech_enabled else "responding"
                            if streamer:
                                streamer.feed(clean_sentence)
                            elif not state["prefix_printed"]:
                                stop_spin.set()
                                spin_t.join()
                                sys.stdout.write(HANA_PREFIX)
                                sys.stdout.flush()
                                state["prefix_printed"] = True
                        sentence_buf = ""

        if is_tool is False:
            clean_sentence = sentence_buf.strip()
            if clean_sentence:
                spinner_state["text"] = "speaking" if _speech_enabled else "responding"
                if streamer:
                    streamer.feed(clean_sentence)

        if is_tool is False:
            display_text = brain.strip_thinking(reply).strip() or reply.strip()
            display_text = _strip_emotion_tags(display_text)
            if _bridge and display_text:
                _bridge.response_signal.emit(display_text)

        if streamer:
            streamer.finish()

        if is_tool is False and not state["prefix_printed"]:
            stop_spin.set()
            spin_t.join()
            sys.stdout.write(HANA_PREFIX)
            sys.stdout.flush()
            display_text = brain.strip_thinking(reply).strip() or reply.strip()
            display_text = _strip_emotion_tags(display_text)
            fast_type(display_text + " ", "")
            state["prefix_printed"] = True

        if is_tool is None:
            is_tool = False

        messages.append({"role": "assistant", "content": reply})

        # Fallback for old single-shot tool logic
        if not was_agent:
            final, used_tool = brain.process(reply, messages, spinner_state=spinner_state)

            stop_spin.set()
            spin_t.join()

            if used_tool:
                final = _re.sub(r'^\s*Hana\s*✦\s*', '', final).strip()
                if not state["prefix_printed"]:
                    sys.stdout.write(HANA_PREFIX)
                    sys.stdout.flush()
                    state["prefix_printed"] = True
                else:
                    sys.stdout.write(f"\n  {DG}↳{RST} ")
                    sys.stdout.flush()

                display_text = final
                if _bridge and display_text:
                    _bridge.response_signal.emit(display_text)
                fast_type(final, "")
                if _speech_enabled:
                    speech.speak(final, blocking=True)
            elif is_tool:
                if not state["prefix_printed"]:
                    sys.stdout.write(HANA_PREFIX)
                    sys.stdout.flush()
                    state["prefix_printed"] = True

                clean = brain.strip_thinking(reply)
                clean = _re.sub(r'```[\s\S]*?```', '', clean).strip()
                clean = _re.sub(r'```[\s\S]*$', '', clean).strip()
                if clean and len(clean) > 5:
                    display_text = clean
                    if _bridge and display_text:
                        _bridge.response_signal.emit(display_text)
                    fast_type(clean, "")
                    if _speech_enabled:
                        speech.speak(clean, blocking=True)
                else:
                    msg = "Done."
                    display_text = msg
                    if _bridge:
                        _bridge.response_signal.emit(msg)
                    fast_type(msg, "")
                    if _speech_enabled:
                        speech.speak(msg, blocking=True)
        else:
            stop_spin.set()
            spin_t.join()

    except Exception as e:
        stop_spin.set()
        spin_t.join()
        print(f"\n  {RD}✦ error:{RST} {GY}{e}{RST}\n")
        display_text = f"Error: {e}"

    _busy.clear()
    _busy_cleared_at = time.time()

    # ── Memory: store both user + assistant messages (non-blocking) ──
    threading.Thread(
        target=brain.process_memory, args=(user_input, "user"), daemon=True
    ).start()
    if display_text:
        threading.Thread(
            target=brain.process_memory, args=(display_text, "assistant"), daemon=True
        ).start()

    return display_text


# ── Voice listening loop ────────────────────────────────────────────────

def _voice_listen_loop():
    """Continuous voice listening → puts results into input queue."""
    while True:
        if not _listening_active:
            time.sleep(0.5)
            continue

        if _busy.is_set():
            time.sleep(0.3)
            continue



        if not _bridge or _bridge.current_state in ("idle", "listening"):
            _emit_state("listening", "Listening...")

        listen_started_at = time.time()
        text = listen.listen_command()

        if text and _listening_active:
            if _busy.is_set():
                continue
            if _busy_cleared_at > listen_started_at:
                continue
            _input_queue.put(text)



def chat():
    messages = [{"role": "system", "content": brain.SYSTEM_PROMPT}]

    if os.getenv("TELEGRAM_BOT_TOKEN"):
        tg_thread = threading.Thread(target=start_telegram_bot, daemon=True)
        tg_thread.start()

    print_banner()
    speech.preload()
    brain.preload_all()  # warm up memory, embeddings, Groq & Cloudflare connections
    _set_status("⠋", P2, "loading models...")
    _emit_state("loading", "Loading models...")
    speech.wait_for_preload(timeout=120)
    brain.wait_for_preload(timeout=30)  # should finish well before speech
    _set_status("◆", GN, "ready — listening")
    _emit_state("idle", "Ready")
    print()

    voice_thread = threading.Thread(target=_voice_listen_loop, daemon=True)
    voice_thread.start()

    while True:
        try:
            user_input = _input_queue.get(timeout=0.5)
        except _queue.Empty:
            continue

        if not user_input:
            continue

        _clear_status()
        sys.stdout.write(f"{YOU_PREFIX}{W}{user_input}{RST}\n")
        sys.stdout.flush()

        lower = user_input.lower().strip()

        if lower in ("quit", "exit", "stop", "goodbye", "bye"):
            print(f"\n\n  {P1}See you later.{RST}\n")
            speech.speak("See you later.", blocking=True)
            # Signal Qt to quit
            app = QApplication.instance()
            if app:
                QTimer.singleShot(0, app.quit)
            break

        if lower in ("clear", "reset", "start over"):
            messages = messages[:1]
            print_banner()
            _set_status("◆", GN, "ready — listening")
            _emit_state("idle", "Ready")
            continue

        process_input(user_input, messages)
        _emit_state("idle", "Ready")

        try:
            suggestions = brain.check_habit_suggestions()
            for s in suggestions:
                _clear_status()
                sys.stdout.write(f"\n  {P2}{BLD}habit{RST} {DG}›{RST}  {GY}{s['message']}{RST}\n")
                sys.stdout.flush()
                if _bridge:
                    _bridge.stream_signal.emit(s['message'])
        except Exception:
            pass

        time.sleep(0.8)
        print()
        _set_status("◆", GN, "listening...")



def _setup_gui():
    """Initialize PyQt6 GUI overlay (tray + spotlight + compact widget)."""
    global _bridge, _gui

    _bridge = _GUIBridge()

    from hana_app.tray import SystemTray
    from hana_app.spotlight_input import SpotlightInput
    from hana_app.compact_widget import CompactWidget

    compact = CompactWidget(_bridge)

    spotlight = SpotlightInput()
    spotlight.text_submitted.connect(lambda text: _input_queue.put(text))

    _bridge.show_spotlight.connect(spotlight.activate)

    tray = SystemTray(_bridge)
    tray.open_spotlight.connect(spotlight.activate)
    tray.toggle_listening.connect(_toggle_listening)
    tray.toggle_speech.connect(_toggle_speech)
    tray.skip_task.connect(_skip_current_task)
    tray.quit_app.connect(_quit_app)

    _gui = {
        "bridge": _bridge,
        "tray": tray,
        "spotlight": spotlight,
        "compact": compact,
    }

    _start_hotkey_listener()


def _toggle_listening(active):
    """Toggle voice listening on/off from tray menu."""
    global _listening_active
    _listening_active = active
    if active:
        _emit_state("listening", "Listening...")
    else:
        _emit_state("idle", "Paused")


def _toggle_speech(enabled):
    """Toggle speech output on/off from tray menu."""
    global _speech_enabled
    _speech_enabled = enabled
    mode = "voice + text" if enabled else "text only"
    print(f"\n  {GY}  ◆ speech: {mode}{RST}")


def _skip_current_task():
    """Abort current processing and return to listening."""
    if _busy.is_set():
        _skip_event.set()
        print(f"\n  {YL}◆ skipping...{RST}")
        _busy.clear()
        _emit_state("idle", "Ready")


def _quit_app():
    """Clean shutdown from tray menu."""
    global _listening_active
    _listening_active = False
    if _gui and _gui.get("tray"):
        _gui["tray"].hide()
    app = QApplication.instance()
    if app:
        app.quit()


def _start_hotkey_listener():
    """Listen for Ctrl+K globally using native macOS NSEvent monitor."""
    _hotkey_started = False

    try:
        from AppKit import NSEvent

        _NS_KEY_DOWN = 1 << 10
        _NS_CTRL_FLAG = 1 << 18

        def _check_ctrl_k(event):
            try:
                flags = event.modifierFlags()
                chars = event.charactersIgnoringModifiers()
                if chars and chars.lower() == 'k' and (flags & _NS_CTRL_FLAG):
                    if _bridge:
                        _bridge.show_spotlight.emit()
            except Exception:
                pass

        def _global_handler(event):
            _check_ctrl_k(event)

        def _local_handler(event):
            _check_ctrl_k(event)
            return event 

        NSEvent.addGlobalMonitorForEventsMatchingMask_handler_(
            _NS_KEY_DOWN, _global_handler
        )
        NSEvent.addLocalMonitorForEventsMatchingMask_handler_(
            _NS_KEY_DOWN, _local_handler
        )
        _hotkey_started = True
        print(f"  {GY}  ◆ Ctrl+K hotkey active (native){RST}")
    except Exception:
        pass

    if not _hotkey_started:
        try:
            from pynput import keyboard

            _ctrl = {"held": False}

            def _on_press(key):
                if key in (keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
                    _ctrl["held"] = True
                elif _ctrl["held"]:
                    try:
                        if hasattr(key, 'char') and key.char == 'k':
                            if _bridge:
                                _bridge.show_spotlight.emit()
                    except AttributeError:
                        pass

            def _on_release(key):
                if key in (keyboard.Key.ctrl_l, keyboard.Key.ctrl_r):
                    _ctrl["held"] = False

            listener = keyboard.Listener(on_press=_on_press, on_release=_on_release)
            listener.daemon = True
            listener.start()
            _hotkey_started = True
            print(f"  {GY}  ◆ Ctrl+K hotkey active (pynput){RST}")
        except Exception:
            pass

    if not _hotkey_started:
        print(f"  {GY}  ⚠ Ctrl+K disabled — grant Accessibility to Terminal in System Settings{RST}")



if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName("HANA")
    app.setQuitOnLastWindowClosed(False)

    try:
        from AppKit import NSApplication, NSApplicationActivationPolicyAccessory
        NSApplication.sharedApplication().setActivationPolicy_(
            NSApplicationActivationPolicyAccessory
        )
    except ImportError:
        pass

    _setup_gui()

    chat_thread = threading.Thread(target=chat, daemon=True)
    chat_thread.start()

    sys.exit(app.exec())
