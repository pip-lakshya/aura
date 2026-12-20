"""AURA application entry point."""

from __future__ import annotations

import sys
import threading
import time

import requests
from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import QApplication

from config import load_env

load_env()

import harness
import llm
import server
from database import init_db
from ui import AuraWindow
from voice import (
    speak,
    stop_speaking,
    AuraAudioEngine,
    transcribe_audio,
    _get_sr_device_index,
)

API_URL = "http://127.0.0.1:5000"

CONVERSATION_HISTORY: list[dict[str, str]] = []
HISTORY_LOCK = threading.Lock()


class UiBridge(QObject):
    add_message = pyqtSignal(str, str)
    set_input = pyqtSignal(str)
    set_status = pyqtSignal(str)
    process_text = pyqtSignal(str)

    # HUD status and analytics signals
    update_mic_level = pyqtSignal(float, float)  # (rms, peak)
    update_spk_level = pyqtSignal(float, float)  # (rms, peak)
    update_graph = pyqtSignal(list)              # list of triples
    set_caption = pyqtSignal(str)


def _history_snapshot() -> list[dict[str, str]]:
    with HISTORY_LOCK:
        return list(CONVERSATION_HISTORY[-10:])


def _remember_turn(role: str, content: str) -> None:
    if not content.strip():
        return
    with HISTORY_LOCK:
        CONVERSATION_HISTORY.append({"role": role, "content": content.strip()})
        del CONVERSATION_HISTORY[:-12]


def start_flask_server() -> threading.Thread:
    def run() -> None:
        server.app.run(
            host="127.0.0.1",
            port=5000,
            debug=False,
            use_reloader=False,
            threaded=True,
        )

    thread = threading.Thread(target=run, name="aura-flask-server", daemon=True)
    thread.start()
    return thread


def wait_for_server(timeout: float = 8.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            response = requests.get(f"{API_URL}/health", timeout=0.5)
            if response.ok:
                return True
        except requests.RequestException:
            time.sleep(0.2)
    return False


def _qt_confirm_cb(name: str, args: dict) -> bool:
    """Confirmation callback for tools. Safe across threads."""
    print(f"[ACTION CONFIRMATION] Allowing {name} with args: {args}")
    return True


def refresh_graph(bridge: UiBridge) -> None:
    """Fetch all triples from server and update UI graph."""
    try:
        response = requests.get(f"{API_URL}/graph", timeout=5)
        if response.ok:
            bridge.update_graph.emit(response.json())
    except Exception:
        pass


def handle_text(
    text: str,
    bridge: UiBridge,
    window: AuraWindow,
    audio_engine: AuraAudioEngine,
    speak_response: bool = True,
) -> None:
    input_text = text.strip()
    if not input_text:
        bridge.set_status.emit("IDLE")
        audio_engine.set_state("wake_word")
        return

    # Check for direct clear chat command
    if input_text.lower().strip() in ("clear all", "clear chat", "clear history", "erase chat", "clear all chats", "clear messages"):
        bridge.add_message.emit("user", input_text)
        window.chat.clear()
        with HISTORY_LOCK:
            CONVERSATION_HISTORY.clear()
        reply = "I have cleared all previous messages and actions, Boss."
        bridge.add_message.emit("aura", reply)
        if speak_response and not window.is_muted():
            bridge.set_status.emit("SPEAKING")
            try:
                speak(reply, on_end=lambda: (bridge.set_status.emit("IDLE"), audio_engine.set_state("wake_word") if audio_engine else None))
            except Exception:
                bridge.set_status.emit("IDLE")
                if audio_engine:
                    audio_engine.set_state("wake_word")
        else:
            bridge.set_status.emit("IDLE")
            if audio_engine:
                audio_engine.set_state("wake_word")
        return

    bridge.add_message.emit("user", input_text)
    _remember_turn("user", input_text)
    bridge.set_status.emit("THINKING...")

    try:
        answer = harness.run(
            input_text,
            history=_history_snapshot(),
            confirm_cb=_qt_confirm_cb,
            on_status=lambda s: bridge.set_status.emit(s.upper()),
        )
    except Exception as exc:
        answer = f"I ran into a problem, Boss: {exc}"

    bridge.add_message.emit("aura", answer)
    _remember_turn("assistant", answer)

    # Always refresh knowledge graph nodes after updates
    refresh_graph(bridge)

    # Only speak if not muted in the UI
    if speak_response and not window.is_muted():
        bridge.set_status.emit("SPEAKING")
        bridge.set_caption.emit(answer)
        try:
            speak(
                answer,
                on_start=None,
                on_end=lambda: (
                    bridge.set_status.emit("IDLE"),
                    bridge.update_spk_level.emit(0.0, 0.0),
                    audio_engine.set_state("wake_word") # resume wake word listening
                ),
                on_level=lambda rms, peak: bridge.update_spk_level.emit(rms, peak),
            )
        except Exception as exc:
            bridge.add_message.emit("aura", f"Speech output is unavailable: {exc}")
            bridge.set_status.emit("IDLE")
            bridge.update_spk_level.emit(0.0, 0.0)
            audio_engine.set_state("wake_word")
    else:
        bridge.set_status.emit("IDLE")
        bridge.update_spk_level.emit(0.0, 0.0)
        audio_engine.set_state("wake_word") # resume wake word listening


def start_text_worker(
    text: str,
    bridge: UiBridge,
    window: AuraWindow,
    audio_engine: AuraAudioEngine,
    speak_response: bool = True,
) -> None:
    thread = threading.Thread(
        target=handle_text,
        args=(text, bridge, window, audio_engine, speak_response),
        name="aura-text-worker",
        daemon=True,
    )
    thread.start()


def main() -> int:
    init_db()
    start_flask_server()

    app = QApplication(sys.argv)
    window = AuraWindow()
    bridge = UiBridge()

    # Bridge signal wiring
    bridge.add_message.connect(window.add_message)
    bridge.set_input.connect(window.set_input_text)
    bridge.set_status.connect(window.set_status)
    bridge.set_caption.connect(window.set_caption)
    bridge.update_mic_level.connect(window.update_mic_level)
    bridge.update_spk_level.connect(window.update_spk_level)
    bridge.update_graph.connect(window.graph_widget.set_triples)

    # Wire text submission (audio_engine bound later in background thread)
    _audio_engine_holder: list = []

    def _submit_text(text: str):
        ae = _audio_engine_holder[0] if _audio_engine_holder else None
        start_text_worker(text, bridge, window, ae, True)

    bridge.process_text.connect(_submit_text)
    window.message_submitted.connect(bridge.process_text.emit)

    def _on_mic_clicked():
        stop_speaking()
        if not _audio_engine_holder:
            bridge.add_message.emit("aura", "Audio engine is initializing. Please wait a moment...")
            return
        ae = _audio_engine_holder[0]
        if ae.state == "recording":
            bridge.set_status.emit("TRANSCRIBING")
            ae.finish_recording()
        else:
            bridge.set_status.emit("LISTENING")
            ae.set_state("recording")

    def _on_stop_clicked():
        stop_speaking()
        bridge.set_status.emit("IDLE")
        bridge.update_spk_level.emit(0.0, 0.0)
        if _audio_engine_holder:
            _audio_engine_holder[0].cancel_recording()

    window.mic_requested.connect(_on_mic_clicked)
    window.stop_requested.connect(_on_stop_clicked)

    def _clear_history():
        with HISTORY_LOCK:
            CONVERSATION_HISTORY.clear()
        print("[AURA] Conversation history cleared.")

    window.chat_cleared.connect(_clear_history)

    window.add_message("AURA", "Systems online. I am ready, Boss.")

    # === SHOW WINDOW IMMEDIATELY ===
    window.show()
    window.raise_()
    window.activateWindow()

    # Ensure window is brought to foreground on Windows
    try:
        import ctypes
        hwnd = int(window.winId())
        ctypes.windll.user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        ctypes.windll.user32.SetForegroundWindow(hwnd)
    except Exception:
        pass

    # Finish heavy init in background after window is visible
    def _late_init():
        # Audio device enumeration (can block several seconds on some systems)
        device_index = _get_sr_device_index()
        audio_engine = AuraAudioEngine(device_index=device_index, sample_rate=48000)
        _audio_engine_holder.append(audio_engine)

        # Wire wake word callback
        def on_wake():
            stop_speaking()
            bridge.set_status.emit("SPEAKING")
            try:
                speak(
                    "Hey Boss, how can I help you?",
                    on_end=lambda: (
                        bridge.set_status.emit("LISTENING"),
                        audio_engine.set_state("recording")
                    )
                )
            except Exception:
                bridge.set_status.emit("LISTENING")
                audio_engine.set_state("recording")

        # Wire voice transcription callback
        def on_record_done(audio):
            bridge.set_status.emit("TRANSCRIBING")
            try:
                text = transcribe_audio(audio)
                if text:
                    bridge.set_input.emit(text)
                    time.sleep(0.4)
                    start_text_worker(text, bridge, window, audio_engine, True)
                    bridge.set_input.emit("")
                else:
                    bridge.set_status.emit("IDLE")
                    audio_engine.set_state("wake_word")
            except Exception as exc:
                bridge.add_message.emit("aura", f"Voice input failed: {exc}")
                bridge.set_status.emit("IDLE")
                audio_engine.set_state("wake_word")

        # Start the persistent audio engine
        audio_engine.start(
            on_level=lambda rms, peak: bridge.update_mic_level.emit(rms, peak),
            on_wake=on_wake,
            on_record_done=on_record_done
        )
        audio_engine.set_state("wake_word")

        # Clean shutdown hook
        original_close = window.closeEvent
        def new_close_event(event):
            audio_engine.stop()
            stop_speaking()
            original_close(event)
        window.closeEvent = new_close_event

        # Wait for Flask then finalize
        if wait_for_server():
            bridge.add_message.emit("AURA", "Local memory server connected.")
            refresh_graph(bridge)
            threading.Thread(target=llm.warmup, name="llm-warmup", daemon=True).start()
        else:
            bridge.add_message.emit("AURA", "Local memory server is still starting.")

        bridge.add_message.emit("AURA", "Wake-word listener started.")

    threading.Thread(target=_late_init, name="aura-late-init", daemon=True).start()

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
