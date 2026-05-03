import os
import tempfile
import threading
import queue
import subprocess
import concurrent.futures

os.environ["OBJC_DISABLE_INITIALIZE_FORK_SAFETY"] = "YES"
os.environ["TOKENIZERS_PARALLELISM"] = "false"
os.environ["USE_TF"] = "0"
os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
TEMP_DIR = os.path.join(BASE_DIR, "temp")
os.makedirs(TEMP_DIR, exist_ok=True)

_preloaded = threading.Event()

SAMPLE_RATE = 24000
REF_AUDIO_PATH = os.path.join(BASE_DIR, "sampleclone.wav")

MODEL_ID = "mlx-community/chatterbox-turbo-4bit"

_mlx_queue = queue.Queue()
_mlx_thread = None
_mlx_started = threading.Event()


def _mlx_worker():
    """Dedicated thread for all MLX Metal operations (load + generate)."""
    _mlx_started.set()
    while True:
        item = _mlx_queue.get()
        if item is None:
            break
        fn, future = item
        try:
            result = fn()
            future.set_result(result)
        except Exception as e:
            future.set_exception(e)


def _ensure_mlx_thread():
    """Start the MLX worker thread if not already running."""
    global _mlx_thread
    if _mlx_thread is None or not _mlx_thread.is_alive():
        _mlx_thread = threading.Thread(target=_mlx_worker, daemon=True, name="mlx-worker")
        _mlx_thread.start()
        _mlx_started.wait()


def _run_on_mlx(fn):
    """Submit a callable to the MLX thread and block until complete."""
    _ensure_mlx_thread()
    future = concurrent.futures.Future()
    _mlx_queue.put((fn, future))
    return future.result()  # blocks caller until MLX thread completes


# ── Model loading (runs on MLX thread) ──────────────────────────────────

_model = None


def _load_model_impl():
    """Load Chatterbox Turbo 4-bit model + prepare voice conditionals. Must run on MLX thread."""
    global _model
    if _model is not None:
        return _model

    import warnings
    import logging
    import sys
    import io

    logging.getLogger("transformers").setLevel(logging.CRITICAL)
    logging.getLogger("huggingface_hub").setLevel(logging.CRITICAL)

    import transformers.modeling_utils
    transformers.logging.set_verbosity_error()

    # Suppress all tqdm progress bars during load
    import tqdm as _tqdm_mod
    _OrigTqdm = _tqdm_mod.tqdm

    class _SilentTqdm(_OrigTqdm):
        def __init__(self, *args, **kwargs):
            kwargs["disable"] = True
            super().__init__(*args, **kwargs)

    _tqdm_mod.tqdm = _SilentTqdm

    # Suppress hardcoded print() calls in Chatterbox internals
    _real_stdout = sys.stdout
    sys.stdout = io.StringIO()

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")

            from mlx_audio.tts.utils import load_model

            # Load Chatterbox Turbo 4-bit model
            _model = load_model(MODEL_ID)

        # Preprocess reference audio: Chatterbox expects 24kHz mono.
        # If the source is stereo or a different sample rate, resample it
        # to avoid degraded cloning accuracy.
        ref_path = _prepare_ref_audio(REF_AUDIO_PATH)

        # Cache voice conditioning from reference audio once during load.
        # prepare_conditionals() extracts speaker embeddings, S3 tokens,
        # and S3Gen decoder conditioning — all cached in _model._conds.
        # Subsequent generate() calls reuse these without re-processing.
        _model.prepare_conditionals(ref_path)
    finally:
        sys.stdout = _real_stdout
        _tqdm_mod.tqdm = _OrigTqdm

    return _model


def _prepare_ref_audio(path):
    """Ensure reference audio is 24kHz mono WAV for optimal cloning."""
    import soundfile as sf
    import numpy as np

    data, sr = sf.read(path)

    # Convert stereo → mono
    if data.ndim == 2:
        data = data.mean(axis=1)

    # Resample to 24kHz if needed
    if sr != SAMPLE_RATE:
        try:
            import librosa
            data = librosa.resample(data, orig_sr=sr, target_sr=SAMPLE_RATE)
        except ImportError:
            # Simple linear interpolation fallback
            ratio = SAMPLE_RATE / sr
            new_len = int(len(data) * ratio)
            x_old = np.linspace(0, 1, len(data))
            x_new = np.linspace(0, 1, new_len)
            data = np.interp(x_new, x_old, data)
        sr = SAMPLE_RATE

    # Normalize volume
    peak = np.max(np.abs(data))
    if peak > 0.01:
        data = data / peak * 0.85

    # Save processed file
    processed_path = os.path.join(TEMP_DIR, "ref_24k_mono.wav")
    sf.write(processed_path, data.astype(np.float32), SAMPLE_RATE)
    return processed_path


def _load_model():
    """Thread-safe model loading — delegates to MLX worker thread."""
    return _run_on_mlx(_load_model_impl)


# ── Core audio generation & playback ────────────────────────────────────

# The only tags Chatterbox Turbo can vocalize (from model docs).
# Anything else (e.g. [smile], [wink]) gets spoken as literal text.
_SUPPORTED_TAGS = {
    "laugh", "chuckle", "sigh", "gasp", "groan",
    "cough", "clear throat", "sniff", "shush",
}

import re as _re_mod
_ANY_BRACKET_TAG_RE = _re_mod.compile(r'\[([^\]]+)\]')

def _sanitize_tags(text):
    """Keep only supported Chatterbox emotion tags; strip everything else."""
    def _replace(m):
        tag = m.group(1).lower().strip()
        if tag in _SUPPORTED_TAGS:
            return m.group(0)  # keep supported tag as-is
        return ""  # remove unsupported tag
    return _ANY_BRACKET_TAG_RE.sub(_replace, text).strip()


def _generate_audio_impl(text):
    """Generate audio on the MLX thread. Returns (numpy_array, sample_rate) or None."""
    import warnings
    import numpy as np
    import sys
    import io

    # Sanitize: strip unsupported tags so they don't get spoken literally
    text = _sanitize_tags(text)
    if not text:
        return None

    global _model
    if _model is None:
        _load_model_impl()

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        try:
            # Suppress tqdm progress bars from Chatterbox internals
            # (T3 token gen + S3Gen mel inference both use tqdm)
            import tqdm as _tqdm_mod
            _OrigTqdm = _tqdm_mod.tqdm

            class _SilentTqdm(_OrigTqdm):
                def __init__(self, *args, **kwargs):
                    kwargs["disable"] = True
                    super().__init__(*args, **kwargs)

            _tqdm_mod.tqdm = _SilentTqdm
            _orig_trange = getattr(_tqdm_mod, "trange", None)
            _tqdm_mod.trange = lambda *a, **kw: _SilentTqdm(range(*a), **kw)

            # Redirect stdout to suppress hardcoded print("S3 Token -> Mel Inference...")
            # from chatterbox_turbo/models/s3gen/flow_matching.py
            _real_stdout = sys.stdout
            sys.stdout = io.StringIO()

            audio = None
            sr = SAMPLE_RATE
            try:
                for result in _model.generate(
                    text=text,
                    temperature=0.65,
                    top_k=150,
                    top_p=0.90,
                    repetition_penalty=1.2,
                    exaggeration=0.55,
                    cfg_weight=0.5,
                    max_tokens=1200,
                ):
                    audio = result.audio
                    sr = getattr(result, "sample_rate", SAMPLE_RATE)
            finally:
                sys.stdout = _real_stdout
                _tqdm_mod.tqdm = _OrigTqdm
                if _orig_trange is not None:
                    _tqdm_mod.trange = _orig_trange
        except Exception as e:
            print(f"[speech] Generation error: {e}")
            return None

    if audio is not None:
        audio_np = np.array(audio)
        if audio_np.ndim == 2:
            audio_np = audio_np[0]

        # Normalize audio to consistent volume
        peak = np.max(np.abs(audio_np))
        if peak > 0.01:
            audio_np = audio_np / peak * 0.7

        return (audio_np, sr)
    return None


def _generate_audio(text, speed=0.9):
    """Generate audio — delegates to MLX worker thread. Safe to call from any thread."""
    return _run_on_mlx(lambda: _generate_audio_impl(text))


def _play_audio_data(audio_np, sample_rate):
    """Save numpy audio to temp WAV and play via afplay."""
    import soundfile as sf

    tmp = tempfile.NamedTemporaryFile(suffix=".wav", delete=False, dir=TEMP_DIR)
    tmp_path = tmp.name
    tmp.close()

    sf.write(tmp_path, audio_np, sample_rate)

    try:
        subprocess.run(
            ["afplay", "-v", "2", tmp_path],
            check=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception:
        pass
    finally:
        try:
            os.unlink(tmp_path)
        except Exception:
            pass


# ── Streaming speech pipeline ──────────────────────────────────────────

class SpeechStream:
    """Overlapping TTS pipeline: generates next sentence while playing current.

    Architecture:
        feed() → [gen_queue] → GenWorker → [play_queue] → PlayWorker → afplay
                                (Thread 1)                 (Thread 2)

    GenWorker submits generation requests to the MLX worker thread, so
    MLX Metal operations are always pinned to a single thread.
    Overlaps generation with playback so perceived latency is minimal.
    """

    def __init__(self, on_audio_ready=None, speed=0.9):
        self._gen_queue = queue.Queue()
        self._play_queue = queue.Queue()
        self._on_audio_ready = on_audio_ready
        self._speed = speed
        self._gen_thread = None
        self._play_thread = None

    def start(self):
        self._gen_thread = threading.Thread(target=self._gen_worker, daemon=True)
        self._play_thread = threading.Thread(target=self._play_worker, daemon=True)
        self._gen_thread.start()
        self._play_thread.start()

    def feed(self, text):
        clean = text.strip()
        if clean:
            self._gen_queue.put(clean)

    def finish(self):
        self._gen_queue.put(None)
        self._gen_thread.join()
        self._play_queue.put(None)
        self._play_thread.join()

    def _gen_worker(self):
        while True:
            text = self._gen_queue.get()
            if text is None:
                break
            # _generate_audio safely delegates to MLX thread
            result = _generate_audio(text, self._speed)
            if result is not None:
                self._play_queue.put((text, result))

    def _play_worker(self):
        while True:
            item = self._play_queue.get()
            if item is None:
                break
            text, (audio_np, sr) = item
            if self._on_audio_ready:
                self._on_audio_ready(text)
            _play_audio_data(audio_np, sr)


# ── Simple one-shot speak ──────────────────────────────────────────────

def speak(text, voice=None, speed=0.9, blocking=False, on_audio_ready=None):
    """Generate and play TTS for a single text."""
    def _run():
        clean = text.strip()
        if not clean:
            return
        result = _generate_audio(clean, speed)
        if result is not None:
            if on_audio_ready:
                on_audio_ready(text)
            _play_audio_data(*result)

    if blocking:
        _run()
    else:
        t = threading.Thread(target=_run, daemon=True)
        t.start()


# ── Preloading ──────────────────────────────────────────────────────────

def preload():
    """Pre-load model, tokenizer, voice conditionals, and warm up MLX kernels in background."""
    def _do_preload():
        # Both load and warm-up run on the same MLX worker thread
        _load_model()
        _generate_audio("Hello.", speed=0.9)
        _preloaded.set()

    t = threading.Thread(target=_do_preload, daemon=True)
    t.start()


def wait_for_preload(timeout=120):
    """Block until model is fully loaded and warmed up."""
    return _preloaded.wait(timeout=timeout)
