"""llm.py - local LLM client (Ollama). Replaces Groq in ai_brain.py.

Setup:  ollama pull qwen2.5:3b     (or qwen3:4b / llama3.2:3b)
env:    AURA_LLM_MODEL, AURA_LLM_URL, AURA_LLM_CTX
"""
import os
import requests

URL = os.getenv("AURA_LLM_URL", "http://localhost:11434")
MODEL = os.getenv("AURA_LLM_MODEL", "qwen2.5:3b")
NUM_CTX = int(os.getenv("AURA_LLM_CTX", "4096"))  # small ctx = less RAM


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
    r = requests.post(f"{URL}/api/chat", json=payload, timeout=timeout)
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
        chat([{"role": "user", "content": "hi"}])
    except Exception as e:
        print("[llm] warmup failed:", e)
