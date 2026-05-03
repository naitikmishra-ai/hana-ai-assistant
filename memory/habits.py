"""
habits.py — Habit learning, prediction, and auto-action system.

Tracks repeated user actions at similar times of day.
When a pattern crosses the frequency threshold, it becomes a stored habit
that can be suggested or auto-triggered.
"""

import logging
from datetime import datetime, timezone, timedelta

from memory.config import (
    HABIT_FREQUENCY_THRESHOLD,
    HABIT_TIME_WINDOW_MINUTES,
    HABIT_SUGGESTION_COOLDOWN,
)

_logger = logging.getLogger("hana.memory")

# ── Action normalization ────────────────────────────────────────────────

# Action phrases that map to normalized action keys
_ACTION_PATTERNS = {
    "open youtube":    "open_youtube",
    "play youtube":    "open_youtube",
    "open spotify":    "open_spotify",
    "play music":      "open_spotify",
    "play songs":      "open_spotify",
    "open instagram":  "open_instagram",
    "check instagram": "open_instagram",
    "open twitter":    "open_twitter",
    "check twitter":   "open_twitter",
    "open whatsapp":   "open_whatsapp",
    "open telegram":   "open_telegram",
    "check email":     "check_email",
    "open mail":       "check_email",
    "open gmail":      "check_email",
    "open chrome":     "open_browser",
    "open safari":     "open_browser",
    "open browser":    "open_browser",
    "open terminal":   "open_terminal",
    "open code":       "open_vscode",
    "open vscode":     "open_vscode",
    "open finder":     "open_finder",
    "weather":         "check_weather",
    "what's the weather": "check_weather",
    "news":            "check_news",
    "what's the news":  "check_news",
}


def normalize_action(user_input: str) -> str | None:
    """Extract a normalized action key from user input, if one exists.
    
    Returns the action key (e.g. 'open_youtube') or None if no known action.
    """
    lower = user_input.lower().strip()
    for phrase, action in _ACTION_PATTERNS.items():
        if phrase in lower:
            return action
    return None


def _extract_time_pattern(timestamp: datetime) -> str:
    """Convert a timestamp to a time-of-day bucket (HH:00 format).
    
    Rounds to the nearest hour for pattern matching.
    """
    # Round to nearest hour
    if timestamp.minute >= 30:
        rounded = timestamp.replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    else:
        rounded = timestamp.replace(minute=0, second=0, microsecond=0)
    return rounded.strftime("%H:00")


class HabitEngine:
    """Tracks, learns, and predicts user behavioral patterns."""

    def __init__(self, storage):
        """
        Args:
            storage: MemoryStorage instance
        """
        self._storage = storage
        self._last_suggestions = {}  # action → last_suggested_timestamp

    def update_habits(self, user_input: str, timestamp: datetime = None):
        """Process a user action and update habit tracking.
        
        If the action is recognized and repeated enough times at similar times,
        it becomes a stored habit.
        
        Args:
            user_input: raw user input text
            timestamp:  when the action happened (defaults to now)
        """
        action = normalize_action(user_input)
        if action is None:
            return  # Not a trackable action

        timestamp = timestamp or datetime.now(timezone.utc)
        time_pattern = _extract_time_pattern(timestamp)

        # Check if this action already exists as a habit
        existing = self._storage.find_habit(action)

        if existing:
            # Update the existing habit: bump frequency, update time pattern
            habit = existing[0]
            self._storage.update_habit(
                habit["id"],
                time_pattern=time_pattern,
                bump_frequency=True
            )
            _logger.info(
                f"Habit updated: {action} (freq: {habit['frequency'] + 1}, "
                f"time: {time_pattern})"
            )
        else:
            # Create a new habit entry
            self._storage.insert_habit(action, time_pattern)
            _logger.info(f"New habit tracked: {action} @ {time_pattern}")

    def check_and_trigger_habits(self, current_time: datetime = None) -> list:
        """Check if any habits should be suggested at the current time.
        
        Returns a list of habit suggestion dicts:
            [{"action": "open_youtube", "frequency": 5, "message": "..."}]
        """
        current_time = current_time or datetime.now(timezone.utc)
        current_hour = int(current_time.strftime("%H"))
        current_pattern = _extract_time_pattern(current_time)

        # Get habits that have crossed the frequency threshold
        mature_habits = self._storage.get_triggerable_habits(HABIT_FREQUENCY_THRESHOLD)
        suggestions = []

        for habit in mature_habits:
            action = habit["action"]
            time_pattern = habit["time_pattern"]

            # Check time match (within the configured window)
            if time_pattern:
                habit_hour = int(time_pattern.split(":")[0])
                hour_diff = abs(current_hour - habit_hour)
                # Account for day wrap (e.g., 23:00 vs 01:00)
                hour_diff = min(hour_diff, 24 - hour_diff)

                if hour_diff > (HABIT_TIME_WINDOW_MINUTES / 60):
                    continue  # Not the right time

            # Check cooldown
            last_suggested = self._last_suggestions.get(action)
            if last_suggested:
                elapsed = (current_time - last_suggested).total_seconds()
                if elapsed < HABIT_SUGGESTION_COOLDOWN:
                    continue  # Too soon to suggest again

            # Build suggestion
            readable = action.replace("_", " ")
            suggestions.append({
                "action": action,
                "frequency": habit["frequency"],
                "time_pattern": time_pattern,
                "message": f"You usually {readable} around this time. Want me to do that?",
            })

            # Update cooldown tracker
            self._last_suggestions[action] = current_time

        if suggestions:
            _logger.info(f"Habit suggestions: {[s['action'] for s in suggestions]}")

        return suggestions

    def get_habit_summary(self) -> str:
        """Generate a human-readable summary of learned habits.
        
        Used for injecting into the LLM context so Hana can reference habits naturally.
        """
        habits = self._storage.get_all_habits()
        if not habits:
            return ""

        lines = []
        for h in habits:
            if h["frequency"] >= HABIT_FREQUENCY_THRESHOLD:
                readable = h["action"].replace("_", " ")
                time_str = f" around {h['time_pattern']}" if h["time_pattern"] else ""
                lines.append(f"User tends to {readable}{time_str} (done {h['frequency']} times)")

        return "\n".join(lines) if lines else ""
