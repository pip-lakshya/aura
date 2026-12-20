"""llm.py - local LLM client (Ollama). Replaces Groq in ai_brain.py.

Setup:  ollama pull qwen2.5:3b     (or qwen3:4b / llama3.2:3b)
env:    AURA_LLM_MODEL, AURA_LLM_URL, AURA_LLM_CTX
"""
import os
import shutil
import subprocess
import time
import requests

URL = os.getenv("AURA_LLM_URL", "http://localhost:11434")
MODEL = os.getenv("AURA_LLM_MODEL", "qwen2.5:3b")
NUM_CTX = int(os.getenv("AURA_LLM_CTX", "4096"))  # small ctx = less RAM


def _find_ollama() -> str | None:
    found = shutil.which("ollama")
    if found:
        return found
    local_app = os.getenv("LOCALAPPDATA", "")
    if local_app:
        candidate = os.path.join(local_app, "Programs", "Ollama", "ollama.exe")
        if os.path.exists(candidate):
            return candidate
    return None


def _is_reachable() -> bool:
    try:
        r = requests.get(f"{URL}/api/tags", timeout=1.5)
        return r.ok
    except Exception:
        return False


def ensure_running(wait_seconds: float = 10.0) -> bool:
    """Start local Ollama server silently if it isn't running yet."""
    if _is_reachable():
        return True
    exe = _find_ollama()
    if not exe:
        return False
    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        subprocess.Popen(
            [exe, "serve"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=creationflags,
        )
    except Exception as e:
        print("[llm] failed to start ollama:", e)
        return False
    deadline = time.time() + wait_seconds
    while time.time() < deadline:
        if _is_reachable():
            return True
        time.sleep(0.5)
    return False


def chat(messages, tools=None, temperature=0.2, timeout=120):
    """One /api/chat call. Returns the assistant message dict:
    {"role": "assistant", "content": str, "tool_calls": [...]?}"""
    payload = {
        "model": MODEL,
        "messages": messages,
        "stream": False,
        "keep_alive": "30m",  # keep model in RAM, avoids reload lag
        "options": {"temperature": temperature, "num_ctx": NUM_CTX},
    }
    if tools:
        payload["tools"] = tools
    try:
        r = requests.post(f"{URL}/api/chat", json=payload, timeout=timeout)
    except requests.ConnectionError:
        if ensure_running():
            r = requests.post(f"{URL}/api/chat", json=payload, timeout=timeout)
        else:
            raise RuntimeError(
                "Local Ollama server is not running. Please start Ollama and try again."
            )
    r.raise_for_status()
    return r.json()["message"]


def simple(prompt, system=None):
    """Plain text completion (use for metadata/triple extraction in ai_brain.py)."""
    msgs = ([{"role": "system", "content": system}] if system else []) + [
        {"role": "user", "content": prompt}
    ]
    return chat(msgs)["content"]


def warmup():
    """Call at startup so first real query isn't slow."""
    try:
        ensure_running()
        chat([{"role": "user", "content": "hi"}])
    except Exception as e:
        print("[llm] warmup failed:", e)
