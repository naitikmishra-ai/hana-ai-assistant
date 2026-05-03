<div align="center">

# 🌸 HANA — AI Desktop Assistant

### Speech-to-Speech AI Companion for macOS

[![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)](https://python.org)
[![macOS](https://img.shields.io/badge/macOS-Apple%20Silicon-000000?logo=apple&logoColor=white)](https://www.apple.com/macos/)
[![License](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
[![Groq](https://img.shields.io/badge/LLM-GPT--OSS--120B-FF6B35?logo=data:image/svg+xml;base64,PHN2ZyB3aWR0aD0iMjQiIGhlaWdodD0iMjQiPjwvc3ZnPg==)](https://groq.com)
[![Telegram](https://img.shields.io/badge/Telegram-Bot%20Bridge-26A5E4?logo=telegram&logoColor=white)](https://core.telegram.org/bots)

**Hana is a fully local, voice-driven AI assistant that lives on your Mac.**  
She can see your screen, control your browser, write code, search the web, and respond with a cloned human voice — all through natural conversation.

<br>

```
  ██╗  ██╗ █████╗ ███╗   ██╗ █████╗
  ██║  ██║██╔══██╗████╗  ██║██╔══██╗
  ███████║███████║██╔██╗ ██║███████║
  ██╔══██║██╔══██║██║╚██╗██║██╔══██║
  ██║  ██║██║  ██║██║ ╚████║██║  ██║
  ╚═╝  ╚═╝╚═╝  ╚═╝╚═╝  ╚═══╝╚═╝  ╚═╝
```

</div>

---

## ✨ What Makes Hana Different

| Feature | Description |
|---------|-------------|
| 🗣 **Real Voice Cloning** | Not a robotic TTS — Hana speaks with a cloned human voice using Chatterbox Turbo (MLX-accelerated on Apple Silicon) |
| 🧠 **Agentic AI Pipeline** | Planner → Executor → Reflector architecture that autonomously decides which tools to use |
| 🌐 **Full Browser Automation** | Controls Chrome via Playwright CDP — searches, clicks, types, opens tabs, plays media |
| 📸 **Computer Vision** | Sees your screen and webcam via Llama 4 Scout multimodal model |
| 💬 **Telegram Remote Control** | Full assistant access from your phone via Telegram bot bridge |
| 🎨 **Native macOS GUI** | Siri-like floating widget, system tray, spotlight input (Ctrl+K) — all PyQt6 |
| 🧩 **Persistent Memory** | Remembers your name, preferences, and past conversations across restarts |
| ⚡ **Sub-second Latency** | Streaming TTS overlaps generation with playback — you hear the first sentence while the rest generates |

---

## 🏗 Architecture

```
┌─────────────────────────────────────────────────────────────────────┐
│                         HANA SYSTEM ARCHITECTURE                    │
├─────────────────────────────────────────────────────────────────────┤
│                                                                     │
│  ┌─────────┐    ┌──────────┐    ┌──────────────────────────────┐   │
│  │  Voice   │───▶│  Listen  │───▶│         Brain (LLM)          │   │
│  │  Input   │    │  (STT)   │    │                              │   │
│  └─────────┘    └──────────┘    │  ┌────────┐  ┌───────────┐  │   │
│                                  │  │Planner │─▶│ Executor  │  │   │
│  ┌─────────┐    ┌──────────┐    │  └────────┘  └─────┬─────┘  │   │
│  │  Text   │───▶│Spotlight │───▶│                     │        │   │
│  │  Input   │    │  (GUI)   │    │  ┌─────────────────▼─────┐  │   │
│  └─────────┘    └──────────┘    │  │      Tool Router       │  │   │
│                                  │  │  ┌───┬───┬───┬───┬───┐ │  │   │
│  ┌─────────┐    ┌──────────┐    │  │  │🔍 │💻 │🌐 │📸 │📱 │ │  │   │
│  │Telegram │───▶│  Bridge  │───▶│  │  │Web│Py │Web│Vis│TG │ │  │   │
│  │  Bot    │    │          │    │  │  └───┴───┴───┴───┴───┘ │  │   │
│  └─────────┘    └──────────┘    │  └─────────────────┬─────┘  │   │
│                                  │              ┌─────▼─────┐  │   │
│  ┌─────────┐    ┌──────────┐    │              │ Reflector  │  │   │
│  │  Audio  │◀───│  Speech  │◀───│              └───────────┘  │   │
│  │  Output │    │  (TTS)   │    └──────────────────────────────┘   │
│  └─────────┘    └──────────┘                                        │
│                                  ┌──────────────────────────────┐   │
│                                  │       Memory System           │   │
│                                  │  ┌──────────┐ ┌───────────┐  │   │
│                                  │  │ Identity │ │ Recall    │  │   │
│                                  │  │ (JSON)   │ │ (JSONL)   │  │   │
│                                  │  └──────────┘ └───────────┘  │   │
│                                  └──────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────┘
```

---

## 🛠 Tech Stack

### Core AI & Inference
| Component | Technology | Purpose |
|-----------|-----------|---------|
| **Primary LLM** | [GPT-OSS-120B](https://groq.com) via Groq | Conversation, reasoning, tool routing |
| **Coding Model** | [GLM-4.7-Flash](https://developers.cloudflare.com/workers-ai/) via Cloudflare | Production-grade code generation |
| **Vision Model** | [Llama 4 Scout 17B](https://groq.com) via Groq | Screen/webcam image analysis |
| **TTS Engine** | [Chatterbox Turbo 4-bit](https://huggingface.co/mlx-community/chatterbox-turbo-4bit) | Voice-cloned speech synthesis |
| **STT Engine** | Google Speech Recognition | Real-time voice transcription |

### Application Layer
| Component | Technology | Purpose |
|-----------|-----------|---------|
| **Desktop GUI** | PyQt6 + native Cocoa APIs | Floating widget, system tray, spotlight input |
| **Browser Engine** | Playwright (Chromium CDP) | Autonomous web navigation & interaction |
| **Telegram Bot** | python-telegram-bot | Remote assistant access via phone |
| **Memory** | JSON + JSONL flat files | Identity facts, conversation history, recall |
| **Audio Pipeline** | MLX Metal + afplay | GPU-accelerated generation, native playback |

### Infrastructure
| Component | Technology | Purpose |
|-----------|-----------|---------|
| **Runtime** | Python 3.10+ | Core language |
| **GPU Acceleration** | Apple MLX (Metal) | TTS model inference on Apple Silicon |
| **Process Architecture** | Multi-threaded | Concurrent voice listening, TTS, GUI, Telegram |
| **HTTP Client** | Persistent `requests.Session` | Connection reuse for API calls |
| **Environment** | python-dotenv | Secrets management |

---

## ⚡ Quick Start

### Prerequisites

- **macOS** with Apple Silicon (M1/M2/M3/M4)
- **Python 3.10+**
- **Google Chrome** installed at default path
- **Microphone** access granted to Terminal/IDE

### Installation

```bash
# Clone the repository
git clone https://github.com/naitikmishra-ai/hana-ai-assistant.git
cd hana-ai-assistant

# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install Python dependencies
pip install -r requirements.txt

# Install Playwright browser
python -m playwright install chromium

# Configure API keys
cp .env.example .env
# Edit .env with your API keys (see API Keys section below)
```

### API Keys Setup

You need at minimum **one Groq API key** to run Hana:

| Service | Required | Free Tier | Get Key |
|---------|----------|-----------|---------|
| **Groq** | ✅ Yes | ✅ Free | [console.groq.com/keys](https://console.groq.com/keys) |
| **Cloudflare Workers AI** | ⚠️ For coding tasks | ✅ Free | [dash.cloudflare.com](https://dash.cloudflare.com) |
| **Telegram Bot** | ❌ Optional | ✅ Free | [@BotFather](https://t.me/BotFather) |

### Run

```bash
python main.py
```

Hana will:
1. Load the TTS model (first run downloads ~2GB, cached after)
2. Display a terminal banner with system status
3. Show a floating widget in the top-right corner
4. Start listening for your voice

---

## 🎯 What Hana Can Do

### 🗣 Voice Conversation
Just speak naturally. Hana understands English and Hindi/Hinglish, always responds in English.

### 💻 Code Generation
> *"Build me a portfolio website with dark mode"*

Hana generates production-ready code using Cloudflare's GLM-4.7-Flash and saves it to your Desktop.

### 🌐 Browser Automation
> *"Play lo-fi music on YouTube and open Google Keep in a new tab"*

Controls Chrome autonomously — navigates, clicks, types, manages multiple tabs.

### 📸 Vision
> *"What's on my screen right now?"*  
> *"What am I holding?"*

Captures your screen or webcam and analyzes it with Llama 4 Scout.

### 🔍 Web Search
> *"What's the latest news about Apple?"*

Searches the web via Groq's compound model and summarizes results.

### 📱 System Control
> *"Open Notes app"*  
> *"Create a folder called Projects on my Desktop"*

Executes Python scripts and terminal commands to control your Mac.

### ⌨️ Text Input
Press **Ctrl+K** anywhere to open the spotlight input — type commands when you can't speak.

### 📲 Telegram Control
Send messages to your Telegram bot to control Hana remotely from your phone.

---

## 📁 Project Structure

```
hana-ai-assistant/
├── main.py                 # Entry point — GUI bridge, voice loop, CLI
├── brain.py                # LLM orchestration, agent system (Planner → Executor → Reflector)
├── speech.py               # Chatterbox Turbo TTS — MLX Metal accelerated
├── listen.py               # Google STT — continuous voice recognition
├── web.py                  # Playwright browser automation agent
├── telegram_bridge.py      # Telegram bot for remote control
│
├── memory/                 # Persistent memory system
│   ├── simple_memory.py    #   Identity extraction + keyword recall
│   ├── embedding.py        #   Semantic embedding utilities
│   ├── retrieval.py        #   Context retrieval engine
│   ├── storage.py          #   SQLite storage backend
│   ├── habits.py           #   Behavior pattern learning
│   ├── evolution.py        #   Memory decay & reinforcement
│   ├── manager.py          #   Full memory manager (advanced)
│   └── config.py           #   Memory system configuration
│
├── hana_app/               # PyQt6 Desktop GUI
│   ├── compact_widget.py   #   Siri-like floating notification panel
│   ├── orb_widget.py       #   Animated orb status indicator
│   ├── spotlight_input.py  #   Ctrl+K text input overlay
│   ├── tray.py             #   System tray menu bar integration
│   ├── styles.py           #   UI theme & design tokens
│   ├── state_manager.py    #   Assistant state machine
│   └── assets/             #   Icons and images
│
├── sampleclone.wav         # Reference voice for TTS cloning
├── requirements.txt        # Python dependencies
├── .env.example            # Environment variable template
├── LICENSE                 # MIT License
└── CONTRIBUTING.md         # Contribution guidelines
```

---

## 🧠 How the Agent System Works

Hana uses a **3-stage agentic pipeline** for complex tasks:

### Stage 1: Planner
The planner receives the user's request and decides:
- **Chat** → Direct LLM response (no tools needed)
- **Plan** → Structured execution plan with tool steps

```json
{
  "type": "plan",
  "steps": [
    {"tool": "search", "input": "Elon Musk latest news", "reason": "Get current info"},
    {"tool": "code", "input": "Build a news dashboard", "depends_on": 0, "reason": "Use search results"}
  ]
}
```

### Stage 2: Executor
Runs each step sequentially, passing results between dependent steps. Available tools:

| Tool | Function |
|------|----------|
| `search` | Web search via Groq compound model |
| `code` | Full code generation + execution pipeline |
| `python` | Quick Python snippet execution |
| `terminal` | Shell command execution |
| `web` | Chrome browser automation |
| `screen` | Screenshot + vision analysis |
| `webcam` | Camera capture + vision analysis |

### Stage 3: Reflector
Reviews all execution results and produces a natural, concise summary for the user.

### Fast Path Optimization
A `quick_classify()` function performs O(1) message classification to skip the expensive planner for:
- **Casual messages** → Direct chat (saves ~5 seconds)
- **Knowledge questions** → Direct chat (saves ~3 seconds)
- **Tool-obvious requests** → Skip to planner immediately

---

## 🔊 Voice Pipeline

```
                    ┌─────────────────────────────────────┐
                    │      Streaming TTS Architecture      │
                    ├─────────────────────────────────────┤
                    │                                     │
  LLM Stream ──▶  Sentence Buffer ──▶  Gen Queue         │
                                         │                │
                                    MLX Worker Thread     │
                                    (Metal GPU)           │
                                         │                │
                                    Play Queue            │
                                         │                │
                                    afplay (macOS)        │
                    │                                     │
                    │  ⚡ Overlapping: generates sentence  │
                    │     N+1 while playing sentence N    │
                    └─────────────────────────────────────┘
```

- **Voice cloning** from a single reference WAV file
- **Emotion tags**: `[laugh]`, `[sigh]`, `[gasp]`, `[chuckle]`, etc.
- **Streaming overlap**: You hear the first sentence while the rest is still being generated
- **MLX Metal acceleration**: All TTS inference runs on Apple Silicon GPU

---

## ⚙️ Configuration

### Voice Settings
Edit `speech.py` to adjust:
- `temperature` — Higher = more expressive (default: 0.65)
- `exaggeration` — Emotion intensity (default: 0.55)
- `top_k` / `top_p` — Sampling diversity
- Reference voice: Replace `sampleclone.wav` with your own voice sample

### Personality
Edit the `SYSTEM_PROMPT` in `brain.py` to customize Hana's personality, response style, language rules, and behavior.

### GUI
Edit `hana_app/styles.py` for colors, fonts, and theme tokens.  
Edit `hana_app/compact_widget.py` for widget dimensions and auto-hide timing.

---

## 🤝 Contributing

Contributions are welcome! See [CONTRIBUTING.md](CONTRIBUTING.md) for setup instructions and guidelines.

## 📄 License

This project is licensed under the MIT License — see [LICENSE](LICENSE) for details.

---

<div align="center">

**Built with ❤️ by [Naitik Mishra](https://github.com/naitikmishra-ai)**

*Hana — your sarcastic, savage, and surprisingly helpful AI best friend.*

</div>
