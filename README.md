# AURA — Adaptive Unified Retrieval Assistant

> **AURA: A Voice-Powered Personal Memory & Knowledge Retrieval System**
>
> *"Your second brain — remember everything, retrieve anything."*

![AURA Interface](assets/interface.png)

---

# Overview

AURA (Adaptive Unified Retrieval Assistant) is an AI-powered desktop assistant designed to act as a personal memory system.

Unlike traditional chatbots that forget conversations, AURA captures, organizes, and retrieves information from your personal knowledge base using natural language, voice commands, and AI-powered semantic understanding.

AURA combines:

* AI Memory Management
* Voice Interaction
* Knowledge Graphs
* Local Database Storage
* Intelligent Retrieval
* Interactive HUD Interface

into a single futuristic desktop application inspired by J.A.R.V.I.S from Iron Man.

---

# Key Features

## Voice-Powered Memory Capture

Speak naturally.

AURA can:

* Listen to voice input
* Convert speech to text
* Understand context
* Store memories automatically

Examples:

```text
I have my Data Engineering internship presentation next Monday.

Remember that I need to submit my project report before Friday.

My Groq API key issue was fixed today.
```

---

## Intelligent Memory Retrieval

Ask questions naturally.

Examples:

```text
Tell me about my internship.

What was I working on last week?

Show memories related to SQL.

What project did I discuss yesterday?
```

AURA searches stored memories and generates contextual answers using AI.

---

## Knowledge Graph Generation

Every memory is analyzed and converted into structured relationships.

Example:

```text
You worked on API refactoring during internship.
```

Extracted as:

```text
You
 └── worked_on
      └── API Refactoring
```

These relationships are visualized in the Cognitive Personality Graph.

---

## AI Memory Tagging

Each memory is automatically classified:

```json
{
  "topic": "Internship",
  "category": "Work",
  "emotion": "Focused",
  "importance": 8,
  "tags": [
    "internship",
    "api",
    "backend"
  ]
}
```

---

## Cognitive Personality Graph

AURA continuously builds a knowledge graph from your memories.

Tracks:

* Projects
* People
* Ideas
* Technologies
* Goals
* Relationships

Interactive graph supports:

* Dragging nodes
* Real-time layout physics
* Dynamic relationship visualization

---

## Conversation Memory

AURA remembers recent conversations.

Example:

```text
User:
Tell me about my internship.

AURA:
You worked on API validation and Flask integration.

User:
Tell me more.

AURA:
You also discussed scheduling, debugging, and deployment.
```

---

## AI Assistant Personality

AURA uses a loyal assistant personality.

Responses are designed to feel like:

```text
Systems online, Boss.

I found 5 relevant memories related to your internship.
```

Inspired by:

* J.A.R.V.I.S.
* Friday
* Personal Digital Twin systems

---

## Text-to-Speech Responses

AURA speaks responses aloud using:

```text
edge-tts (with offline pyttsx3 SAPI5 fallback)
```

Features:

* Natural sounding voice
* Automatic offline fallback via `pyttsx3`
* Real-time playback & acoustic echo shield (prevents mic feedback)
* Mute support
* Audio visualization

---

## Agentic Desktop Automation (`harness.py`)

AURA now includes a tool-calling agent powered by a local Ollama LLM (`llm.py`) that executes real desktop tasks on Windows:

* **Coding Problem Solver (`solve_coding_problem` & `open_tab_in_brave`)**: Opens *any* coding problem (by name, interview topic, or `potd` for Problem of the Day) on LeetCode or GeeksforGeeks in a new Brave tab, generates the optimal Python 3 + C++ solution, opens it in Notepad, and copies it to clipboard.
* **WhatsApp & Group Messaging (`send_whatsapp`, `send_whatsapp_group`)**: Send direct messages to saved contacts / phone numbers or messages into named WhatsApp groups.
* **Email Sending (`send_email`)**: Direct SMTP sending (if configured in `.env`) with automatic Gmail Web Compose fallback.
* **Active Browser & Cursor Control (`search_in_active_browser`, `type_here`, `type_text`, `press_key`, `scroll_page`)**: Search in the currently focused browser tab or type at the active cursor without switching windows.
* **Directory & App Control (`search_and_open_directory`, `open_directory`, `open_app`, `youtube_search`)**: Fuzzy-search local project folders and open them in File Explorer, launch or bring apps to focus, and play/search on YouTube.
* **Smart HUD Controls**: Toggleable `MIC` button, dustbin clear-all chat button (erases UI messages and resets conversation history), and personalized user name header (`AURA_USER_NAME`).

---

## Real-Time Audio Monitoring

AURA monitors:

### Microphone Input

Displays:

```text
MIC IN
```

with live amplitude meter.

### System Output

Displays:

```text
SYS OUT
```

with live speech playback levels.

---

# Architecture

```text
User
 │
 ▼
Voice Input
 │
 ▼
Speech Recognition
 │
 ▼
Groq Whisper STT
 │
 ▼
AURA Brain / Agent Harness (`harness.py`)
 │
 ▼
Local Ollama LLM (`llm.py`, auto-started) + Optional Groq Fallback
 │
 ├── Desktop & Browser Tools
 │
 ├── Memory Tagging
 │
 ├── Relationship Extraction
 │
 └── Query Resolution
 │
 ▼
SQLite Database
 │
 ├── Memories
 ├── Tags
 ├── Retrieval Logs
 └── Knowledge Triples
 │
 ▼
PyQt6 HUD Interface
```

---

# Technology Stack

## Backend

* Python 3.12
* Flask
* Flask-CORS
* SQLite

---

## AI Layer

* Local LLM via Ollama (`qwen2.5:3b` default, configurable via `AURA_LLM_MODEL`)
* Agentic tool-calling loop (`harness.py`)
* Groq API (optional Whisper STT / LLM fallback)

---

## Voice Layer

* SpeechRecognition
* PyAudio / sounddevice
* edge-tts (>= 7.3.1)
* pyttsx3 (offline SAPI5 fallback)
* pygame
* pyautogui & pyperclip (desktop automation)

---

## Interface

* PyQt6
* QPainter
* Custom HUD Components

---

## Visualization

* Force Directed Graph
* Real-Time Physics Simulation

---

# Database Design

## Memories

Stores:

```text
memory_id
content
timestamp
topic
category
emotion
importance
```

---

## Tags

Stores:

```text
tag_id
tag_name
```

---

## Memory Tags

Many-to-many relationship:

```text
memory_id
tag_id
```

---

## Retrieval Logs

Stores:

```text
query
timestamp
results
```

Used for analytics.

---

## Knowledge Triples

Stores:

```text
source
relation
target
memory_id
timestamp
```

Example:

```text
You
 └── learned
      └── Flask
```

---

# Project Structure

```text
AURA/
│
├── assets/
│   ├── logo.png
│   └── logo.ico
│
├── ai_brain.py
├── config.py
├── database.py
├── harness.py
├── llm.py
├── main.py
├── server.py
├── seed_memories.py
├── ui.py
├── voice.py
│
├── requirements.txt
├── .env.example
├── README.md
│
├── contacts.json         # local only (gitignored)
└── aura_memory.db        # local only (gitignored)
```

---

# Installation

Clone repository:

```bash
git clone https://github.com/pip-lakshya/AURA.git
cd AURA
```

Create virtual environment:

```bash
python -m venv venv
```

Activate:

### Windows

```bash
venv\Scripts\activate
```

### Linux

```bash
source venv/bin/activate
```

Install dependencies:

```bash
pip install -r requirements.txt
```

---

# Environment Variables

Create:

```text
.env
```

Example:

```env
GROQ_API_KEY=YOUR_API_KEY
AURA_USER_NAME=LAKSHYA

AURA_INPUT_DEVICE=
AURA_SAMPLE_RATE=48000
AURA_SILENCE_THRESHOLD=0.00035
AURA_TTS_VOICE=en-US-AriaNeural

# Local LLM (Ollama) — run: ollama pull qwen2.5:3b
AURA_LLM_MODEL=qwen2.5:3b
AURA_LLM_URL=http://localhost:11434
AURA_LLM_CTX=4096

# Optional SMTP Email (falls back to Gmail Web Compose if unset)
SMTP_EMAIL=
SMTP_PASSWORD=
SMTP_SERVER=smtp.gmail.com
SMTP_PORT=465
```

---

# Running AURA

```bash
python main.py
```

---

# Build Desktop Application

Using the spec file (recommended — includes assets and hidden imports):

```bash
pyinstaller --noconfirm AURA.spec
```

Or manually:

```bash
pyinstaller --onedir --windowed --icon=assets/logo.ico --add-data "assets;assets" --name AURA main.py
```

After building:

* Always run **`dist/AURA/AURA.exe`** (do **not** run `build/AURA/AURA.exe` — `build/` only holds intermediate files).
* Copy your `.env` (and optionally `contacts.json` and `aura_memory.db`) into `dist/AURA/`.
* Make sure Ollama is installed with your model pulled (`ollama pull qwen2.5:3b`). AURA auto-starts `ollama serve` silently in the background if it isn't already running.
* Temporary TTS audio files (`scratch/tts_out.mp3` / `tts_out.wav`) are created automatically at runtime.

---

# Use Cases

### Students

Remember:

* Assignments
* Notes
* Exams
* Projects

---

### Developers

Track:

* Bugs
* Decisions
* Architecture
* Research

---

### Researchers

Maintain:

* Knowledge Base
* Citations
* Findings
* Experiments

---

### Personal Productivity

Store:

* Goals
* Ideas
* Meetings
* Reflections

---

# Why AURA?

Most assistants answer questions.

AURA remembers.

Most note-taking apps store information.

AURA understands relationships.

Most chatbots forget.

AURA builds a living knowledge graph of your life, projects, and ideas.

---

# Author

**Lakshya Bhandari**

B.Tech CSE (Data Science)
SKIT, Jaipur

**AURA — Adaptive Unified Retrieval Assistant**

*"Your memories. Organized. Searchable. Alive."* 🚀
