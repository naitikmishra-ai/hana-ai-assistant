import speech_recognition as sr
import sys
import os
import threading
import time

def _c(code):
    return f"\033[38;5;{code}m"

P2 = _c(177)
GY = _c(245)
RST = "\033[0m"
DG = _c(240)


def _suppress_stderr():
    """Redirect fd 2 to /dev/null. Returns the saved fd."""
    try:
        old = os.dup(2)
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, 2)
        os.close(devnull)
        return old
    except Exception:
        return None

def _restore_stderr(old):
    """Restore fd 2 from saved fd."""
    if old is not None:
        try:
            os.dup2(old, 2)
            os.close(old)
        except Exception:
            pass


_recognizer = None
_mic_source = None
_recognizer_lock = threading.Lock()
_calibrated = False


def _get_recognizer():
    """Lazy-init a single Recognizer with tuned silence-detection."""
    global _recognizer, _calibrated
    if _recognizer is None:
        with _recognizer_lock:
            if _recognizer is None:
                r = sr.Recognizer()

                r.pause_threshold = 1.5
                r.phrase_threshold = 0.5
                r.non_speaking_duration = 0.6

                r.dynamic_energy_threshold = True
                r.energy_threshold = 300

                _recognizer = r
                _calibrated = False
    return _recognizer


def _one_time_calibrate(source):
    """Calibrate ambient noise once on first use, not every call."""
    global _calibrated
    if not _calibrated:
        r = _get_recognizer()
        r.adjust_for_ambient_noise(source, duration=0.8)
        _calibrated = True


def listen_command():
    """
    Captures a single voice command from the microphone using Google STT.
    Returns the transcribed text, or "" on failure/silence.

    Behavior:
      - Waits indefinitely for the user to start speaking (no timeout).
      - Once speech starts, records until 2.0s of silence (natural stop).
      - Hard cap of 30s per phrase to prevent infinite recording.
      - One-time ambient noise calibration (not per-call).
    """
    old_err = _suppress_stderr()
    try:
        r = _get_recognizer()
        with sr.Microphone() as source:
            _restore_stderr(old_err)
            old_err = None

            _one_time_calibrate(source)

            try:
                audio = r.listen(source, phrase_time_limit=30)

                sys.stdout.write(f"\r  {P2}●{RST} {GY}Recognizing...{RST}         ")
                sys.stdout.flush()

                text = r.recognize_google(audio, language="en-IN")

                sys.stdout.write("\r" + " " * 55 + "\r")
                sys.stdout.flush()

                clean = text.strip()
                if clean:
                    return clean
                return ""

            except sr.WaitTimeoutError:
                sys.stdout.write("\r" + " " * 55 + "\r")
                sys.stdout.flush()
            except sr.UnknownValueError:
                sys.stdout.write("\r" + " " * 55 + "\r")
                sys.stdout.flush()
            except sr.RequestError as e:
                sys.stdout.write("\r" + " " * 55 + "\r")
                sys.stdout.flush()
                print(f"  {GY}(Speech service error: {e}){RST}")
    except Exception as e:
        if old_err is not None:
            _restore_stderr(old_err)
        sys.stdout.write("\r" + " " * 55 + "\r")
        sys.stdout.flush()
        print(f"  {GY}(Microphone error: {e}){RST}")

    return ""


def recalibrate():
    """Force recalibration on next listen call (e.g. after changing environment)."""
    global _calibrated
    _calibrated = False
