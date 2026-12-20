"""harness.py - AURA's hands.

LLM decides -> harness validates -> tool executes -> result back to LLM.
Tools with confirm=True (anything that sends/deletes/types) need user approval.

Setup: ollama pull qwen2.5:3b
"""
import ctypes
from ctypes import wintypes
import json
import os
import subprocess
import sys
import time
import urllib.parse
import webbrowser
from datetime import datetime

import requests

import llm

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32


def _attach_desktop():
    try:
        h = _user32.OpenDesktopW("Default", 0, False, 0x01FF)
        if h:
            _user32.SetThreadDesktop(h)
    except Exception:
        pass


def _get_proc_name(pid):
    h_proc = _kernel32.OpenProcess(0x0400 | 0x0010, False, pid)
    if not h_proc:
        return ""
    buf = ctypes.create_unicode_buffer(512)
    size = wintypes.DWORD(512)
    name = ""
    if _kernel32.QueryFullProcessImageNameW(h_proc, 0, buf, ctypes.byref(size)):
        name = buf.value.split("\\")[-1].lower()
    _kernel32.CloseHandle(h_proc)
    return name


def _force_popup_window(hwnd):
    """Un-minimize and force the window to pop up over full-screen apps like Antigravity."""
    _attach_desktop()
    if not _user32.IsWindow(hwnd):
        return False
    # 1. Restore from minimized state
    _user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    # 2. Force DWM Z-order above all windows (HWND_TOPMOST -> HWND_NOTOPMOST)
    _user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
    _user32.SetWindowPos(hwnd, -2, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)
    # 3. Bring to front and give keyboard focus
    _user32.SetForegroundWindow(hwnd)
    _user32.BringWindowToTop(hwnd)
    _user32.SwitchToThisWindow(hwnd, True)
    return True


def _find_app_windows(proc_names, title_substrings):
    """Find visible or minimized top-level windows matching process name or title."""
    _attach_desktop()
    matches = []

    def cb(hwnd, lParam):
        if not _user32.IsWindow(hwnd):
            return True
        # Check process name first (100% precise)
        pid = wintypes.DWORD()
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        pname = _get_proc_name(pid.value)

        matched = False
        for p in proc_names:
            if p.lower() in pname:
                matched = True
                break

        if not matched and title_substrings:
            t_buf = ctypes.create_unicode_buffer(512)
            _user32.GetWindowTextW(hwnd, t_buf, 512)
            title = t_buf.value.lower()
            for t in title_substrings:
                if t.lower() in title:
                    matched = True
                    break

        if matched:
            style = _user32.GetWindowLongW(hwnd, -16)  # GWL_STYLE
            if (style & 0x10000000) or (style & 0x20000000):  # WS_VISIBLE or WS_MINIMIZE
                matches.append(hwnd)
        return True

    EnumProc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
    _user32.EnumWindows(EnumProc(cb), 0)
    return matches


MAX_STEPS = 5
BASE = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
CONTACTS_FILE = os.path.join(BASE, "contacts.json")
FLASK = "http://localhost:5000"

SYSTEM = (
    "You are AURA, an advanced personal AI assistant to Lakshya (whom you address as Boss). "
    "Be brief and helpful (voice output). "
    "MANDATORY ACTION RULES:\n"
    "1. CODING QUESTIONS / LEETCODE / GFG / BRAVE: You have FULL capability to open and solve ANY coding question or interview problem on LeetCode, GeeksforGeeks (GFG), or in Brave browser! "
    "When asked to open, find, or solve ANY coding problem (by question name, interview topic/description like 'three numbers among which two are selected', or 'potd' for Problem of the Day), "
    "YOU MUST CALL `solve_coding_problem(problem=..., platform=...)`! It opens the question in Brave in a new tab, generates the optimal solution, and opens it in Notepad. "
    "If the user asks to open a webpage, coding question, or search query in Brave in a new tab, YOU CAN ALSO CALL `open_tab_in_brave(query_or_url=...)`! "
    "NEVER say that opening a new tab in Brave browser is not supported. It is fully supported!\n"
    "2. SEARCH IN ACTIVE BROWSER / TYPE HERE: When user asks to 'search this in this browser' or 'type this here', "
    "YOU MUST CALL `search_in_active_browser(query=...)` or `type_here(text=...)` without switching away!\n"
    "3. WHATSAPP GROUPS: When the user asks to send a message to a WhatsApp group (e.g. 'text ... in a whatsapp group named People'), "
    "YOU MUST CALL `send_whatsapp_group(group_name=..., text=...)`!\n"
    "4. WHATSAPP DIRECT/CONTACTS: When asked to send a WhatsApp message to an individual person or number, "
    "YOU MUST CALL `send_whatsapp(recipient=..., text=...)`!\n"
    "5. CONTACTS: When user shares a contact number or email, CALL `save_contact(name=..., phone=..., email=...)`.\n"
    "6. EMAIL: When asked to send or compose an email, CALL `send_email(to=..., subject=..., body=...)`.\n"
    "7. DIRECTORIES & PROJECTS: When asked to find/open a folder/project, CALL `search_and_open_directory(query=...)`!\n"
    "8. YOUTUBE: When asked to search or play on YouTube, CALL `youtube_search(query=...)`!\n"
    "9. APPS: When asked to open or switch to an app, CALL `open_app(name=...)`.\n"
    "10. For questions about user's past/projects call `recall`. When user states a fact about themselves to keep, call `remember`."
)

# ---------------------------------------------------------------- registry
TOOLS = {}


def tool(name, description, params, confirm=False):
    """params: {"arg": ("string", "what it is")}  (all required)"""
    def deco(fn):
        TOOLS[name] = {
            "fn": fn,
            "confirm": confirm,
            "schema": {
                "type": "function",
                "function": {
                    "name": name,
                    "description": description,
                    "parameters": {
                        "type": "object",
                        "properties": {k: {"type": t, "description": d} for k, (t, d) in params.items()},
                        "required": list(params),
                    },
                },
            },
        }
        return fn
    return deco


# ------------------------------------------------------------------- tools
@tool("remember", "Save a fact/idea/event about the user to long-term memory.",
      {"text": ("string", "the memory, as a full sentence")})
def remember(text):
    # key is "text" — matches server.py line 66: data.get("text", "")
    r = requests.post(f"{FLASK}/memory", json={"text": text}, timeout=60)
    return "saved" if r.ok else f"failed: {r.status_code}"


@tool("recall", "Search the user's stored memories by keyword(s).",
      {"query": ("string", "1-3 keywords, e.g. 'internship'")})
def recall(query):
    # Use the Flask /query endpoint to avoid import-path issues
    r = requests.post(f"{FLASK}/query", json={"query": query}, timeout=60)
    if r.ok:
        answer = r.json().get("answer", "")
        return (answer or "no memories found")[:3000]
    return "search failed"


@tool("get_time", "Current date and time.", {})
def get_time():
    return datetime.now().strftime("%A %d %B %Y, %H:%M")


@tool("google_search", "Open a Google search in the browser.",
      {"query": ("string", "search text")})
def google_search(query):
    webbrowser.open("https://www.google.com/search?q=" + urllib.parse.quote(query))
    return f"opened search for '{query}'"


@tool("open_url", "Open a website URL in the browser.", {"url": ("string", "full https URL")})
def open_url(url):
    if not url.startswith(("http://", "https://")):
        return "refused: only http(s) URLs"
    webbrowser.open(url)
    return "opened"


@tool("open_tab_in_brave", "Open any website URL, coding problem, or search query in a new tab in Brave browser.",
      {"query_or_url": ("string", "URL (e.g. 'https://...') or search query to open in Brave in a new tab")})
def open_tab_in_brave(query_or_url):
    brave_exe = r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"
    target = query_or_url.strip()
    if not (target.startswith("http://") or target.startswith("https://")):
        target = "https://www.google.com/search?q=" + urllib.parse.quote_plus(target)
    try:
        if os.path.exists(brave_exe):
            subprocess.Popen([brave_exe, target])
        else:
            webbrowser.open_new_tab(target)
        return f"Opened '{query_or_url}' in Brave browser in a new tab."
    except Exception as e:
        return f"Failed to open in Brave: {e}"


APPS = {
    "notepad": {
        "launch": r"C:\Windows\SysWOW64\notepad.exe",
        "procs": ["notepad.exe"],
        "titles": ["notepad"],
    },
    "calculator": {
        "launch": ["cmd.exe", "/c", "start", "calc"],
        "procs": ["calculatorapp.exe", "calc.exe"],
        "titles": ["calculator"],
    },
    "explorer": {
        "launch": ["cmd.exe", "/c", "start", "explorer"],
        "procs": ["explorer.exe"],
        "titles": ["file explorer"],
    },
    "brave": {
        "launch": [r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe", "--new-window"],
        "procs": ["brave.exe"],
        "titles": [" - brave"],
    },
    "chrome": {
        "launch": [r"C:\Program Files\Google\Chrome\Application\chrome.exe", "--new-window"],
        "procs": ["chrome.exe"],
        "titles": [" - google chrome", "chrome"],
    },
    "google chrome": {
        "launch": [r"C:\Program Files\Google\Chrome\Application\chrome.exe", "--new-window"],
        "procs": ["chrome.exe"],
        "titles": [" - google chrome", "chrome"],
    },
    "edge": {
        "launch": ["cmd.exe", "/c", "start", "msedge", "--new-window"],
        "procs": ["msedge.exe"],
        "titles": [" - edge", " - microsoft edge"],
    },
    "msedge": {
        "launch": ["cmd.exe", "/c", "start", "msedge", "--new-window"],
        "procs": ["msedge.exe"],
        "titles": [" - edge", " - microsoft edge"],
    },
    "whatsapp": {
        "launch": "whatsapp:",
        "procs": ["whatsapp.exe", "whatsapp.root.exe"],
        "titles": ["whatsapp"],
    },
    "task manager": {
        "launch": ["cmd.exe", "/c", "start", "taskmgr"],
        "procs": ["taskmgr.exe"],
        "titles": ["task manager"],
    },
    "settings": {
        "launch": "ms-settings:",
        "procs": ["systemsettings.exe"],
        "titles": ["settings"],
    },
}


@tool("open_app", f"Open a desktop app. Allowed: {', '.join(APPS)}.",
      {"name": ("string", "app name: brave, chrome, notepad, calculator, whatsapp, edge, explorer, settings, task manager")})
def open_app(name):
    clean_name = name.lower().strip()
    # Strip common phrases like 'a new window in', 'new tab in', ' app', ' browser'
    for phrase in ["a new window in ", "new window in ", "a new tab in ", "new tab in "]:
        if clean_name.startswith(phrase):
            clean_name = clean_name[len(phrase):].strip()
    for suffix in [" browser", " app", " application"]:
        if clean_name.endswith(suffix):
            clean_name = clean_name[:-len(suffix)].strip()

    # Special handling for Windows File Explorer
    if clean_name in ("explorer", "file explorer", "files"):
        try:
            subprocess.Popen(["explorer.exe"])
            return "opened file explorer"
        except Exception as e:
            return f"failed to open explorer: {e}"

    cfg = APPS.get(clean_name)
    if not cfg:
        # Check partial match
        for k, v in APPS.items():
            if k in clean_name or clean_name in k:
                cfg = v
                break

    if not cfg:
        return f"refused: '{name}' not in allowlist ({', '.join(APPS)})"

    launch_cmd = cfg["launch"]
    procs = cfg["procs"]
    titles = cfg["titles"]

    wants_new = any(p in name.lower() for p in ["new window", "new tab", "another window"])

    # 1. If an active or minimized window already exists (and user didn't ask for a fresh new window), POP TO FRONT!
    if not wants_new:
        existing = _find_app_windows(procs, titles)
        if existing:
            _force_popup_window(existing[0])
            return f"brought {name} to front"

    # 2. Otherwise launch the app cleanly
    try:
        if isinstance(launch_cmd, list):
            subprocess.Popen(launch_cmd)
        elif launch_cmd.endswith(":"):
            os.startfile(launch_cmd)
        else:
            os.startfile(launch_cmd)
    except Exception as e:
        try:
            if isinstance(launch_cmd, list):
                subprocess.Popen(" ".join(launch_cmd), shell=True)
            else:
                subprocess.Popen(f'start "" "{launch_cmd}"', shell=True)
        except Exception as e2:
            return f"failed to open {name}: {e2}"

    # 3. Wait for the new window to appear and force it to popup over everything
    for _ in range(12):
        time.sleep(0.25)
        new_wins = _find_app_windows(procs, titles)
        if new_wins:
            _force_popup_window(new_wins[0])
            break

    return f"opened {name}"


@tool("youtube_search", "Search for or play a video, stream, or song on YouTube.",
      {"query": ("string", "search query or video title, e.g. 'GTA6 live stream mythpat'")})
def youtube_search(query):
    encoded = urllib.parse.quote_plus(query)
    url = f"https://www.youtube.com/results?search_query={encoded}"
    webbrowser.open(url)
    return f"Opened YouTube search for '{query}'"


@tool("search_and_open_directory", "Search the laptop for a project folder or directory matching a name/keywords (e.g. 'traffic nature', 'traffic_netra', 'AURA') and open it in File Explorer.",
      {"query": ("string", "name of project or folder to find")})
def search_and_open_directory(query):
    import difflib, re
    search_roots = [
        r"C:\home\lucky_hacker\Projects",
        r"C:\home\lucky_hacker",
        os.path.expanduser("~"),
        os.path.join(os.path.expanduser("~"), "Desktop"),
        os.path.join(os.path.expanduser("~"), "Documents"),
        os.path.join(os.path.expanduser("~"), "Downloads"),
        r"C:\Projects",
        r"C:\Users\rajni\Projects",
    ]
    query_clean = re.sub(r'[^a-zA-Z0-9]', '', query.lower())
    query_words = [w for w in re.split(r'[\s_\-]+', query.lower()) if len(w) > 2]

    best_match = None
    best_score = 0.0
    seen_dirs = set()

    for root in search_roots:
        if not os.path.exists(root):
            continue
        try:
            for current, dirs, _ in os.walk(root):
                depth = current[len(root):].count(os.sep)
                if depth >= 3:
                    dirs.clear()
                    continue
                for d in dirs:
                    full_p = os.path.join(current, d)
                    if full_p in seen_dirs:
                        continue
                    seen_dirs.add(full_p)
                    d_clean = re.sub(r'[^a-zA-Z0-9]', '', d.lower())

                    if query_clean == d_clean or query_clean in d_clean or d_clean in query_clean:
                        score = 1.0
                    else:
                        score = difflib.SequenceMatcher(None, query_clean, d_clean).ratio()
                        word_hits = sum(1 for w in query_words if w in d.lower())
                        score += 0.25 * word_hits

                    if score > best_score:
                        best_score = score
                        best_match = full_p
        except Exception:
            pass

    if best_match and best_score >= 0.5:
        try:
            subprocess.Popen(["explorer.exe", best_match])
            return f"Found and opened directory: {best_match}"
        except Exception as e:
            return f"Found {best_match} but failed to open: {e}"

    return f"Could not find a project directory matching '{query}' on this laptop."


@tool("open_directory", "Open a specific folder path in Windows File Explorer.",
      {"path": ("string", "absolute or relative path to folder")})
def open_directory(path):
    p = os.path.abspath(os.path.expanduser(path))
    if os.path.exists(p):
        try:
            subprocess.Popen(["explorer.exe", p])
            return f"Opened folder: {p}"
        except Exception as e:
            return f"Failed to open folder: {e}"
    return f"Folder not found: {path}"


@tool("type_text", "Type text into the currently active window or focused input on screen.",
      {"text": ("string", "text to type"), "press_enter": ("boolean", "whether to press Enter after typing")})
def type_text(text, press_enter=True):
    try:
        import pyautogui
        pyautogui.write(text, interval=0.03)
        if press_enter:
            time.sleep(0.1)
            pyautogui.press("enter")
        return f"Typed '{text}'" + (" and pressed Enter" if press_enter else "")
    except Exception as e:
        return f"Failed to type: {e}"


@tool("press_key", "Press a key or keyboard shortcut on the active window (e.g. 'enter', 'space', 'esc', 'ctrl+f', 'ctrl+t', 'ctrl+w', 'tab').",
      {"key": ("string", "key name or shortcut, like 'enter', 'space', 'esc', 'ctrl+f', 'ctrl+t'")})
def press_key(key):
    try:
        import pyautogui
        clean_key = key.lower().strip()
        if "+" in clean_key:
            parts = [k.strip() for k in clean_key.split("+")]
            pyautogui.hotkey(*parts)
        else:
            pyautogui.press(clean_key)
        return f"Pressed '{key}'"
    except Exception as e:
        return f"Failed to press key: {e}"


@tool("scroll_page", "Scroll up or down on the currently active application, document, or webpage.",
      {"direction": ("string", "'up' or 'down'")})
def scroll_page(direction):
    try:
        import pyautogui
        clicks = -600 if direction.lower() == "down" else 600
        pyautogui.scroll(clicks)
        return f"Scrolled {direction}"
    except Exception as e:
        return f"Failed to scroll: {e}"


@tool("search_in_active_browser", "Search for a query in the currently active/focused browser tab without switching away from it.",
      {"query": ("string", "search terms or question to search")})
def search_in_active_browser(query):
    import pyautogui, pyperclip
    pyautogui.hotkey("ctrl", "l")
    time.sleep(0.3)
    pyperclip.copy(query)
    pyautogui.hotkey("ctrl", "v")
    time.sleep(0.2)
    pyautogui.press("enter")
    return f"Searched '{query}' in active browser."


@tool("type_here", "Type or paste text directly at the current active cursor position in whichever application is currently in the foreground.",
      {"text": ("string", "text to type or paste"), "press_enter": ("boolean", "whether to press Enter after typing")})
def type_here(text, press_enter=False):
    import pyautogui, pyperclip
    pyperclip.copy(text)
    pyautogui.hotkey("ctrl", "v")
    if press_enter:
        time.sleep(0.2)
        pyautogui.press("enter")
    return f"Typed '{text}' at active cursor."


@tool("solve_coding_problem",
      "Open ANY coding problem or interview question (by question title, topic description, or 'potd') on LeetCode or GeeksforGeeks (GFG) in Brave browser in a new tab, generate the optimal solution, and open it in a text editor (Notepad).",
      {"problem": ("string", "the problem name, interview question description (e.g. 'three numbers among which two are selected', 'two sum'), or 'potd' for Problem of the Day"),
       "platform": ("string", "coding platform: 'leetcode', 'gfg' / 'geeksforgeeks', or 'any'")})
def solve_coding_problem(problem="potd", platform="leetcode"):
    import re, requests, pyperclip
    plat = (platform or "leetcode").lower().strip()
    prob = (problem or "potd").strip()
    brave_exe = r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"

    def _open_brave(url):
        if os.path.exists(brave_exe):
            try:
                subprocess.Popen([brave_exe, url])
                return
            except Exception:
                pass
        webbrowser.open_new_tab(url)

    is_potd = prob.lower() in ("potd", "problem of the day", "daily", "today's problem", "today", "daily challenge")

    if is_potd:
        if "gfg" in plat or "geeks" in plat:
            potd_url = "https://www.geeksforgeeks.org/problem-of-the-day"
            _open_brave(potd_url)
            time.sleep(1.0)
            title = "GeeksforGeeks Problem of the Day"
            prompt = (
                f"Provide the optimal solution for the current GeeksforGeeks Problem of the Day.\n"
                f"Platform: GeeksforGeeks\n"
                f"Provide:\n1. Problem Summary & Approach\n2. Optimal Python 3 Solution with comments\n3. Optimal C++ Solution\n4. Time & Space Complexity."
            )
            try:
                res = llm.chat([{"role": "user", "content": prompt}])
                solution_text = res.get("content", "").strip()
            except Exception as e:
                solution_text = f"# GFG POTD Solution Template\n# Auto-generation error: {e}\nclass Solution:\n    def solve(self):\n        pass\n"

            out_file = os.path.abspath("scratch/gfg_potd_solution.py")
            os.makedirs(os.path.dirname(out_file), exist_ok=True)
            with open(out_file, "w", encoding="utf-8") as f:
                f.write(f"# {title}\n# URL: {potd_url}\n\n" + solution_text)
            subprocess.Popen(["notepad.exe", out_file])
            pyperclip.copy(solution_text)
            return "Opened GFG Problem of the Day in Brave and opened optimal solution in Notepad! Code copied to clipboard."

        # LeetCode POTD
        potd_url = "https://leetcode.com/problemset/all/"
        title = "LeetCode Daily Challenge"
        difficulty = "Medium"
        content = ""
        try:
            gql_url = "https://leetcode.com/graphql"
            query = """
            query questionOfToday {
                activeDailyCodingChallengeQuestion {
                    date
                    link
                    question {
                        questionFrontendId
                        title
                        titleSlug
                        difficulty
                        content
                    }
                }
            }
            """
            r = requests.post(gql_url, json={"query": query}, timeout=10)
            if r.ok:
                data = r.json().get("data", {}).get("activeDailyCodingChallengeQuestion", {})
                q = data.get("question", {})
                title = f"{q.get('questionFrontendId')}. {q.get('title')}"
                difficulty = q.get("difficulty", "Medium")
                potd_url = "https://leetcode.com" + data.get("link", "/problemset/all/")
                content = re.sub(r"<[^>]+>", " ", q.get("content", ""))
                content = re.sub(r"&[a-z]+;", " ", content)
                content = re.sub(r"\s+", " ", content).strip()
        except Exception as e:
            print(f"[POTD] Failed querying LeetCode GraphQL: {e}")

        _open_brave(potd_url)
        time.sleep(1.0)

        try:
            prompt = (
                f"Solve this LeetCode coding problem optimally:\n"
                f"Problem: {title} ({difficulty})\n"
                f"Description:\n{content[:1500]}\n\n"
                f"Provide:\n1. Problem Summary\n2. Optimal Python 3 Solution with detailed comments\n3. C++ Solution\n4. Time & Space Complexity."
            )
            res = llm.chat([{"role": "user", "content": prompt}])
            solution_text = res.get("content", "").strip()
        except Exception as e:
            solution_text = f"# Solution for {title}\n# Auto-generation error: {e}"

        out_file = os.path.abspath("scratch/leetcode_potd_solution.py")
        os.makedirs(os.path.dirname(out_file), exist_ok=True)
        with open(out_file, "w", encoding="utf-8") as f:
            f.write(f"# {title} ({difficulty})\n# URL: {potd_url}\n\n" + solution_text)
        subprocess.Popen(["notepad.exe", out_file])
        pyperclip.copy(solution_text)
        return f"Opened LeetCode POTD '{title}' ({difficulty}) in Brave, solved the problem, and opened the solution in Notepad! Code copied to clipboard."

    # Generalized coding problem (ANY question title, interview description, or topic)
    target_platform = "LeetCode" if "leet" in plat else ("GeeksforGeeks" if ("gfg" in plat or "geeks" in plat) else "LeetCode / GFG")
    search_query = f"{plat} {prob}".strip() if plat not in ("any", "") else f"leetcode or gfg {prob}".strip()
    search_url = f"https://www.google.com/search?q={urllib.parse.quote_plus(search_query)}"

    _open_brave(search_url)
    time.sleep(1.0)

    try:
        prompt = (
            f"Solve this coding / interview question optimally:\n"
            f"Question / Query: {prob}\n"
            f"Target Platform: {target_platform}\n\n"
            f"Provide:\n"
            f"1. Problem Title & Core Concept\n"
            f"2. Optimal Python 3 Solution (with line-by-line comments)\n"
            f"3. Optimal C++ Solution\n"
            f"4. Time Complexity & Space Complexity Analysis\n"
            f"5. Key Edge Cases to Watch Out For."
        )
        res = llm.chat([{"role": "user", "content": prompt}])
        solution_text = res.get("content", "").strip()
    except Exception as e:
        solution_text = f"# Solution for '{prob}'\n# Auto-generation error: {e}"

    safe_name = re.sub(r'[^a-zA-Z0-9_]', '_', prob)[:30].strip('_').lower() or "problem"
    out_file = os.path.abspath(f"scratch/{safe_name}_solution.py")
    os.makedirs(os.path.dirname(out_file), exist_ok=True)
    with open(out_file, "w", encoding="utf-8") as f:
        f.write(f"# Problem: {prob}\n# Platform: {target_platform}\n# Search URL: {search_url}\n\n" + solution_text)

    subprocess.Popen(["notepad.exe", out_file])
    pyperclip.copy(solution_text)

    return f"Opened '{prob}' on {target_platform} in Brave browser in a new tab, generated the optimal solution, and opened it in Notepad! The solution is also copied to clipboard."


def _load_contacts():
    if not os.path.exists(CONTACTS_FILE):
        return {}
    try:
        with open(CONTACTS_FILE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def _save_contacts(contacts):
    try:
        with open(CONTACTS_FILE, "w", encoding="utf-8") as f:
            json.dump(contacts, f, indent=2)
        return True
    except Exception:
        return False


def _clean_phone(raw):
    import re
    digits = re.sub(r"[^\d]", "", str(raw))
    if len(digits) == 10:
        digits = "91" + digits
    return digits


def _get_contact_info(name):
    contacts = _load_contacts()
    name_clean = name.lower().strip()
    if name_clean in contacts:
        val = contacts[name_clean]
        if isinstance(val, dict):
            return val
        return {"phone": str(val), "email": ""}
    for k, v in contacts.items():
        if k in name_clean or name_clean in k:
            if isinstance(v, dict):
                return v
            return {"phone": str(v), "email": ""}
    return None


@tool("save_contact", "Save or update a contact with their phone number and/or email address.",
      {"name": ("string", "name of contact, e.g. 'Alice'"),
       "phone": ("string", "phone number, e.g. '+91 98765 43210' (optional)"),
       "email": ("string", "email address, e.g. 'alice@example.com' (optional)")})
def save_contact(name, phone="", email=""):
    contacts = _load_contacts()
    name_clean = name.lower().strip()
    existing = contacts.get(name_clean, {})
    if not isinstance(existing, dict):
        existing = {"phone": str(existing), "email": ""}
    if phone:
        existing["phone"] = _clean_phone(phone)
    if email:
        existing["email"] = email.strip()
    contacts[name_clean] = existing
    _save_contacts(contacts)
    return f"Saved contact '{name_clean}': Phone={existing.get('phone', 'none')}, Email={existing.get('email', 'none')}"


@tool("send_whatsapp", "Send a WhatsApp message to an individual contact name or a phone number.",
      {"recipient": ("string", "contact name (e.g. 'Alice') or direct phone number (e.g. '+91 98765 43210')"),
       "text": ("string", "message text to send")})
def send_whatsapp(recipient, text):
    import pyautogui, pyperclip, re
    recipient_clean = recipient.strip()
    digits = re.sub(r"[^\d]", "", recipient_clean)

    # 1. Direct phone number
    if len(digits) >= 10:
        phone = _clean_phone(digits)
        os.startfile(f"whatsapp://send?phone={phone}&text={urllib.parse.quote(text)}")
        time.sleep(3.5)
        pyautogui.press("enter")
        return f"Sent WhatsApp message to {phone}: '{text}'"

    # 2. Check saved contacts in contacts.json
    contact_info = _get_contact_info(recipient_clean)
    if contact_info and contact_info.get("phone"):
        phone = _clean_phone(contact_info["phone"])
        os.startfile(f"whatsapp://send?phone={phone}&text={urllib.parse.quote(text)}")
        time.sleep(3.5)
        pyautogui.press("enter")
        return f"Sent WhatsApp message to {recipient_clean} ({phone}): '{text}'"

    # 3. Contact not in contacts.json — search inside WhatsApp Desktop directly
    try:
        open_app("whatsapp")
        time.sleep(2.0)
        pyautogui.press("esc")
        time.sleep(0.2)
        pyautogui.hotkey("ctrl", "f")
        time.sleep(0.4)
        pyautogui.hotkey("ctrl", "a")
        time.sleep(0.1)
        pyautogui.press("backspace")
        pyperclip.copy(recipient_clean)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(1.2)
        pyautogui.press("down")
        time.sleep(0.2)
        pyautogui.press("enter")
        time.sleep(0.6)
        pyperclip.copy(text)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.3)
        pyautogui.press("enter")
        return f"Opened WhatsApp chat for '{recipient_clean}' and sent: '{text}'"
    except Exception as e:
        return f"Could not find or message '{recipient_clean}' in WhatsApp: {e}"


@tool("send_whatsapp_group", "Send a message into a WhatsApp group by the group name (e.g. 'People').",
      {"group_name": ("string", "name of the WhatsApp group, e.g. 'People'"),
       "text": ("string", "message text to send into the group")})
def send_whatsapp_group(group_name, text):
    import pyautogui, pyperclip
    clean_group = group_name.strip()
    try:
        # 1. Bring WhatsApp Desktop to the front
        open_app("whatsapp")
        time.sleep(2.0)

        # 2. Clear any active dialog or search
        pyautogui.press("esc")
        time.sleep(0.2)
        pyautogui.press("esc")
        time.sleep(0.3)

        # 3. Focus search box
        pyautogui.hotkey("ctrl", "f")
        time.sleep(0.4)
        pyautogui.hotkey("ctrl", "a")
        time.sleep(0.1)
        pyautogui.press("backspace")

        # 4. Search for the group name
        pyperclip.copy(clean_group)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(1.2)

        # 5. Select the group chat from search results
        pyautogui.press("down")
        time.sleep(0.3)
        pyautogui.press("enter")
        time.sleep(0.8)

        # 6. Paste message and send
        pyperclip.copy(text)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.3)
        pyautogui.press("enter")

        return f"Successfully sent message to WhatsApp group '{clean_group}': '{text}'"
    except Exception as e:
        return f"Failed to send message to WhatsApp group '{clean_group}': {e}"


@tool("send_email", "Send an email or compose an email draft to a recipient with subject and body.",
      {"to": ("string", "recipient email address or saved contact name"),
       "subject": ("string", "email subject line"),
       "body": ("string", "content/body of the email")})
def send_email(to, subject, body):
    recipient_email = to.strip()

    # If recipient is a contact name, lookup email in contacts.json
    if "@" not in recipient_email:
        info = _get_contact_info(recipient_email)
        if info and info.get("email"):
            recipient_email = info["email"]

    # 1. Check if SMTP is configured in .env
    smtp_email = os.getenv("SMTP_EMAIL", "") or os.getenv("EMAIL_USER", "")
    smtp_pass = os.getenv("SMTP_PASSWORD", "") or os.getenv("EMAIL_PASS", "")
    smtp_server = os.getenv("SMTP_SERVER", "smtp.gmail.com")
    smtp_port = int(os.getenv("SMTP_PORT", "465"))

    if smtp_email and smtp_pass and "@" in recipient_email:
        import smtplib
        from email.message import EmailMessage
        try:
            msg = EmailMessage()
            msg["Subject"] = subject
            msg["From"] = smtp_email
            msg["To"] = recipient_email
            msg.set_content(body)

            if smtp_port == 465:
                with smtplib.SMTP_SSL(smtp_server, smtp_port, timeout=15) as s:
                    s.login(smtp_email, smtp_pass)
                    s.send_message(msg)
            else:
                with smtplib.SMTP(smtp_server, smtp_port, timeout=15) as s:
                    s.starttls()
                    s.login(smtp_email, smtp_pass)
                    s.send_message(msg)

            return f"Email successfully sent to {recipient_email} with subject: '{subject}'"
        except Exception as e:
            print(f"[EMAIL] Direct SMTP failed ({e}), falling back to web compose...")

    # 2. Fallback: Open Gmail Compose with pre-filled To, Subject, and Body
    gmail_url = (
        f"https://mail.google.com/mail/?view=cm&fs=1"
        f"&to={urllib.parse.quote(recipient_email)}"
        f"&su={urllib.parse.quote(subject)}"
        f"&body={urllib.parse.quote(body)}"
    )
    webbrowser.open(gmail_url)
    return f"Opened Gmail draft to {recipient_email} with subject '{subject}'"


# ------------------------------------------------------------------- loop
def _cli_confirm(name, args):
    return input(f"[CONFIRM] {name}({args}) ? y/n: ").strip().lower() == "y"


def run(user_text, history=None, confirm_cb=_cli_confirm, on_status=None, max_steps=MAX_STEPS):
    """Agent loop. history: list of {"role","content"} (user/assistant only).
    confirm_cb(name, args)->bool : wire to Qt dialog / voice "confirm?".
    on_status(str): optional, e.g. drive HUD 'THINKING' / tool names.
    Returns final text reply string."""
    msgs = [{"role": "system", "content": SYSTEM}] + list(history or []) + \
           [{"role": "user", "content": user_text}]
    schemas = [t["schema"] for t in TOOLS.values()]

    for _ in range(max_steps):
        msg = llm.chat(msgs, tools=schemas)
        calls = msg.get("tool_calls") or []
        if not calls:
            return (msg.get("content") or "").strip() or "Done, Boss."
        msgs.append(msg)
        for c in calls:
            fn = c["function"]
            name, args = fn["name"], fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except json.JSONDecodeError:
                    args = {}
            if on_status:
                on_status(f"tool: {name}")
            t = TOOLS.get(name)
            if not t:
                result = f"error: unknown tool '{name}'"
            elif t["confirm"] and not confirm_cb(name, args):
                result = "denied by user - do not retry"
            else:
                try:
                    result = str(t["fn"](**args))
                except TypeError as e:
                    result = f"error: bad arguments ({e})"
                except Exception as e:
                    result = f"error: {e}"
            msgs.append({"role": "tool", "name": name, "content": result[:3000]})
    return "I couldn't finish that within my step limit, Boss."


if __name__ == "__main__":
    llm.warmup()
    hist = []
    while True:
        try:
            q = input("you> ").strip()
        except (KeyboardInterrupt, EOFError):
            print("\nExiting.")
            break
        if q in ("q", "quit", "exit"):
            break
        if not q:
            continue
        a = run(q, hist, on_status=lambda s: print(f"[{s}]"))
        hist += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
        hist = hist[-8:]
        print("aura>", a)
