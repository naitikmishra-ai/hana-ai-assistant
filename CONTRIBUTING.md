# Contributing to HANA

Thanks for considering contributing to HANA! Here's how to get started.

## 🛠 Development Setup

1. **Fork & clone** the repository
2. Create a virtual environment:
   ```bash
   python3 -m venv venv
   source venv/bin/activate
   ```
3. Install dependencies:
   ```bash
   pip install -r requirements.txt
   python -m playwright install chromium
   ```
4. Copy and configure environment:
   ```bash
   cp .env.example .env
   # Fill in your API keys
   ```
5. Run the assistant:
   ```bash
   python main.py
   ```

## 📁 Project Structure

| Module | Purpose |
|--------|---------|
| `main.py` | Entry point, GUI bridge, voice loop, CLI interface |
| `brain.py` | LLM orchestration, agent system, tool execution |
| `speech.py` | Chatterbox Turbo TTS pipeline (MLX Metal) |
| `listen.py` | Google STT voice recognition |
| `web.py` | Playwright browser automation agent |
| `telegram_bridge.py` | Telegram bot remote control |
| `memory/` | Identity extraction, conversation recall |
| `hana_app/` | PyQt6 GUI components (tray, widget, spotlight) |

## ✅ Pull Request Guidelines

- Keep PRs focused on a single feature or fix
- Test on macOS with Apple Silicon before submitting
- Don't commit `.env` files or API keys
- Follow existing code style (no linter enforced, but keep it clean)

## 🐛 Bug Reports

Open an issue with:
- macOS version and chip (M1/M2/M3/M4)
- Python version
- Steps to reproduce
- Error output / traceback

## 💡 Feature Ideas

Open a discussion or issue with the `enhancement` label. Some areas that could use work:

- Windows/Linux support
- Additional TTS voices
- Plugin system for custom tools
- Improved memory with vector search
- Multi-language support beyond English/Hindi
