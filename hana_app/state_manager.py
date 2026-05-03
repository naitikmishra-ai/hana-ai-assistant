"""
state_manager.py — Central state machine for HANA Desktop Assistant.

Manages assistant states (IDLE, LISTENING, PROCESSING, SPEAKING) and
emits Qt signals consumed by the orb, chat widget, and main window.
Thread-safe for use from AssistantThread.
"""

from PyQt6.QtCore import QObject, pyqtSignal, QMutex


class AssistantState:
    """State constants."""
    IDLE = "idle"
    LISTENING = "listening"
    PROCESSING = "processing"
    SPEAKING = "speaking"
    LOADING = "loading"


class StateManager(QObject):
    """
    Singleton-like state manager that emits signals on state transitions.
    Thread-safe — can be updated from QThread workers.
    """

    # Signals
    state_changed = pyqtSignal(str)          # New state string
    status_text_changed = pyqtSignal(str)    # Status line text
    listening_toggled = pyqtSignal(bool)     # Listening on/off

    def __init__(self, parent=None):
        super().__init__(parent)
        self._mutex = QMutex()
        self._state = AssistantState.LOADING
        self._status_text = "Loading..."
        self._is_listening = False

    @property
    def state(self) -> str:
        return self._state

    @property
    def status_text(self) -> str:
        return self._status_text

    @property
    def is_listening(self) -> bool:
        return self._is_listening

    def set_state(self, new_state: str, status_text: str = ""):
        """Thread-safe state transition."""
        self._mutex.lock()
        changed = self._state != new_state
        self._state = new_state
        if status_text:
            self._status_text = status_text
        elif new_state == AssistantState.IDLE:
            self._status_text = "Ready"
        elif new_state == AssistantState.LISTENING:
            self._status_text = "Listening..."
        elif new_state == AssistantState.PROCESSING:
            self._status_text = "Thinking..."
        elif new_state == AssistantState.SPEAKING:
            self._status_text = "Speaking..."
        elif new_state == AssistantState.LOADING:
            self._status_text = "Loading..."
        self._mutex.unlock()

        if changed:
            self.state_changed.emit(new_state)
        self.status_text_changed.emit(self._status_text)

    def set_listening(self, enabled: bool):
        """Toggle voice listening mode."""
        self._mutex.lock()
        self._is_listening = enabled
        self._mutex.unlock()
        self.listening_toggled.emit(enabled)

        if enabled and self._state == AssistantState.IDLE:
            self.set_state(AssistantState.LISTENING)
        elif not enabled and self._state == AssistantState.LISTENING:
            self.set_state(AssistantState.IDLE)
