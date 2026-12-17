"""
WiFi Mouse maison - serveur PC
Installation :  pip install -r requirements.txt
Lancement    :  python server.py
L'appli téléphone (même WiFi) découvre ce PC automatiquement et le propose
dans la liste des appareils disponibles : aucun PIN, aucune IP à saisir.
Attention : tout appareil du réseau local peut alors contrôler ce PC.
À n'utiliser que sur un WiFi de confiance.

Fichiers créés à côté du script :
  trusted.json  appareils appairés (supprime-le pour tous les révoquer)
  apps.json     applis du lanceur : {"Nom": "commande"}  (modifie-le librement)

Fonctions : souris/clavier, raccourcis, média, web, lanceur d'applis,
            bureau à distance (mss + pillow), gestionnaire de fichiers.
"""
import asyncio
import hashlib
import io
import json
import os
import pathlib
import re
import shutil
import secrets
import socket
import string
import subprocess
import sys
import threading
import time
import urllib.parse
import uuid
import webbrowser

# Doit être fait AVANT pynput/mss : coordonnées écran identiques partout (Windows HiDPI)
if os.name == "nt":
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass

# Journal mis en place AVANT les imports tiers (aiohttp, pynput) : en mode
# sans console (pythonw.exe), un module manquant doit laisser une trace dans
# logs/server.log au lieu de tuer le serveur en silence.
LOG_DIR = pathlib.Path(__file__).parent / "logs"
_log_file = None
try:
    LOG_DIR.mkdir(exist_ok=True)
    _log_file = open(LOG_DIR / "server.log", "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = _log_file
    if sys.stderr is None:
        sys.stderr = _log_file
except OSError:
    pass

if __name__ == "__main__":
    _startup = (f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] Démarrage WiFi Mouse "
                f"— Python {sys.version.split()[0]} : {sys.executable}")
    print(_startup, flush=True)
    if _log_file is not None and sys.stdout is not _log_file:
        _log_file.write(_startup + "\n")

from aiohttp import web, WSMsgType

VERSION = "0.4.0"
GITHUB_REPO = "dartist-fr/WifiMouse"

try:
    from pynput.keyboard import Controller as Keyboard, Key
    from pynput.mouse import Button, Controller as Mouse
    HAVE_INPUT = True
except Exception:  # headless / tests / pynput absent : le serveur démarre quand même
    HAVE_INPUT = False

    class _FakeAttr:
        def __getattr__(self, name):
            return name

    Key = _FakeAttr()
    Button = _FakeAttr()

    class _FakeController:
        """Contrôleur factice : enregistre les appels, ne touche pas au système."""
        def __init__(self):
            self.position = (0, 0)
            self.calls = []
        def move(self, dx, dy):
            self.calls.append(("move", dx, dy))
            self.position = (self.position[0] + dx, self.position[1] + dy)
        def click(self, button, n=1): self.calls.append(("click", button, n))
        def press(self, key): self.calls.append(("press", key))
        def release(self, key): self.calls.append(("release", key))
        def scroll(self, dx, dy): self.calls.append(("scroll", dx, dy))
        def type(self, text): self.calls.append(("type", text))

    Mouse = _FakeController
    Keyboard = _FakeController

try:
    import screen_brightness_control as sbc
    HAVE_BRIGHTNESS = os.name == "nt"
except ImportError:
    sbc = None
    HAVE_BRIGHTNESS = False

try:
    import mss
    from PIL import Image, ImageDraw
    HAVE_SCREEN = True
except Exception:
    HAVE_SCREEN = False

PORT = 8765
MAX_TEXT = 10000
MAX_CLIPBOARD = 100000
FEATURES = {"screen": HAVE_SCREEN, "brightness": HAVE_BRIGHTNESS, "input": HAVE_INPUT,
            "clipboard": True, "presentation": True, "power": os.name == "nt",
            "share": True, "update": True, "files": True, "apps": True}


def format_mac(node):
    """Formate un entier MAC (uuid.getnode) en AA:BB:CC:DD:EE:FF, ou None si invalide."""
    try:
        node = int(node)
    except (TypeError, ValueError):
        return None
    if node <= 0 or node >= 1 << 48:
        return None
    # Bit multicast du premier octet : uuid.getnode() renvoie un nombre
    # aléatoire (bit positionné) quand aucune MAC réelle n'est trouvée.
    if (node >> 40) & 1:
        return None
    return ":".join(f"{(node >> shift) & 0xFF:02X}" for shift in range(40, -1, -8))


def get_mac():
    try:
        return format_mac(uuid.getnode())
    except Exception:
        return None


def server_info():
    mac = get_mac()
    return {"app": "WiFiMouse", "name": socket.gethostname(),
            "hostname": socket.gethostname(), "port": PORT,
            "version": VERSION, "protocol": 1, "mac": mac,
            "wol_available": bool(mac), "features": dict(FEATURES)}

DISCOVERY_PORT = 8766  # UDP : l'appli téléphone cherche les PC WiFiMouse ici
SERVER_DIR = pathlib.Path(__file__).parent
ROOT = SERVER_DIR.parent
WEB = ROOT / "web"
TRUSTED_FILE = SERVER_DIR / "trusted.json"
APPS_FILE = SERVER_DIR / "apps.json"

DEFAULT_APPS = {
    "Chrome": {"cmd": 'start "" chrome', "icon": "🌐"},
    "Explorateur": {"cmd": "explorer", "icon": "📁"},
    "Bloc-notes": {"cmd": "notepad", "icon": "📝"},
    "Calculatrice": {"cmd": "calc", "icon": "🧮"},
    "Paramètres": {"cmd": "start ms-settings:", "icon": "⚙️"},
    "Terminal": {"cmd": "start wt", "icon": "⌨️"},
    "Tâches": {"cmd": "taskmgr", "icon": "📊"},
}


def apps_list():
    out = []
    for name, v in load_apps().items():
        if isinstance(v, dict):
            out.append({"name": name, "icon": v.get("icon", ""), "kind": v.get("kind", "command"),
                        "id": v.get("id", name), "favorite": bool(v.get("favorite"))})
        else:
            out.append({"name": name, "icon": "", "kind": "command", "id": name, "favorite": False})
    out.sort(key=lambda a: (not a["favorite"], a["name"].casefold()))
    return out


def _discover_apps_uncached():
    """Détecte les raccourcis Windows, dont les PWA Chrome installées."""
    if os.name != "nt":
        return []
    script = r'''
$ErrorActionPreference = 'SilentlyContinue'
$dirs = @(
  "$env:APPDATA\Microsoft\Windows\Start Menu\Programs",
  "$env:ProgramData\Microsoft\Windows\Start Menu\Programs",
  "$env:USERPROFILE\Desktop",
  "$env:PUBLIC\Desktop"
)
$files = foreach ($dir in $dirs) {
  if (Test-Path -LiteralPath $dir) {
    Get-ChildItem -LiteralPath $dir -Filter *.lnk -File -Recurse -ErrorAction SilentlyContinue
  }
}
$wsh = New-Object -ComObject WScript.Shell
$items = foreach ($file in $files) {
  try {
    $link = $wsh.CreateShortcut($file.FullName)
    if ($link.TargetPath) {
      [pscustomobject]@{
        name = [IO.Path]::GetFileNameWithoutExtension($file.Name)
        shortcut = $file.FullName
        target = $link.TargetPath
        arguments = $link.Arguments
        icon = $link.IconLocation
      }
    }
  } catch {}
}
ConvertTo-Json -InputObject @($items) -Compress -Depth 3
'''
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True, text=True, timeout=20, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
        if result.returncode != 0 or not result.stdout.strip():
            return []
        rows = json.loads(result.stdout)
        if isinstance(rows, dict):
            rows = [rows]
        found, seen = [], set()
        for row in rows:
            name = str(row.get("name") or "").strip()
            shortcut = str(row.get("shortcut") or "")
            target = str(row.get("target") or "")
            args = str(row.get("arguments") or "")
            if not name or not shortcut or not target or name.lower() in {"uninstall", "readme"}:
                continue
            key = (shortcut.lower(), target.lower(), args.lower())
            if key in seen:
                continue
            seen.add(key)
            is_chrome = "chrome.exe" in target.lower() or "chrome_proxy.exe" in target.lower()
            is_pwa = is_chrome and ("--app-id=" in args.lower() or "--app=" in args.lower()
                                    or "chrome apps" in shortcut.lower())
            app_id = hashlib.sha256((shortcut + "|" + target + "|" + args).encode("utf-8")).hexdigest()[:20]
            found.append({
                "id": app_id, "name": name, "icon": "🌐" if is_pwa else "🖥️",
                "kind": "chrome_pwa" if is_pwa else "windows",
                "shortcut": shortcut, "target": target, "arguments": args
            })
        return sorted(found, key=lambda a: a["name"].casefold())
    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError):
        return []


_discover_cache = {"at": 0.0, "apps": None}


def discover_apps(force=False):
    """Détection cachée 60 s : PowerShell est lent, inutile à chaque connexion."""
    now = time.monotonic()
    if not force and _discover_cache["apps"] is not None and now - _discover_cache["at"] < 60:
        return list(_discover_cache["apps"])
    apps = _discover_apps_uncached()
    _discover_cache.update(at=now, apps=apps)
    return list(apps)


def save_apps(apps):
    APPS_FILE.write_text(json.dumps(apps, indent=2, ensure_ascii=False), encoding="utf-8")


def app_command(name):
    v = load_apps().get(name)
    return v.get("cmd") if isinstance(v, dict) and v.get("kind", "command") == "command" else (v if isinstance(v, str) else None)


def load_apps():
    if not APPS_FILE.exists():
        APPS_FILE.write_text(json.dumps(DEFAULT_APPS, indent=2, ensure_ascii=False), encoding="utf-8")
    try:
        return json.loads(APPS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def load_trusted():
    try:
        return set(json.loads(TRUSTED_FILE.read_text()))
    except (OSError, ValueError):
        return set()


TRUSTED = load_trusted()

def get_brightness():
    if not HAVE_BRIGHTNESS:
        return None
    try:
        values = sbc.get_brightness(display=0)
        if isinstance(values, list):
            values = values[0] if values else None
        return int(values) if values is not None else None
    except Exception:
        return None


def set_brightness(value):
    if not HAVE_BRIGHTNESS:
        return False
    try:
        sbc.set_brightness(max(0, min(100, int(value))), display=0)
        return True
    except Exception as e:
        print("Erreur luminosité :", e)
        return False


def trust_new_device():
    token = secrets.token_urlsafe(24)
    TRUSTED.add(token)
    TRUSTED_FILE.write_text(json.dumps(sorted(TRUSTED)))
    return token


mouse = Mouse()
kb = Keyboard()

BUTTONS = {"left": Button.left, "right": Button.right, "middle": Button.middle}

KEYS = {
    "enter": Key.enter, "backspace": Key.backspace, "tab": Key.tab,
    "esc": Key.esc, "space": Key.space, "delete": Key.delete,
    "up": Key.up, "down": Key.down, "left": Key.left, "right": Key.right,
    "home": Key.home, "end": Key.end, "insert": Key.insert, "pageup": Key.page_up,
    "pagedown": Key.page_down, "win": Key.cmd, "ctrl": Key.ctrl,
    "alt": Key.alt, "shift": Key.shift,
    "volup": Key.media_volume_up, "voldown": Key.media_volume_down,
    "mute": Key.media_volume_mute, "play": Key.media_play_pause,
    "next": Key.media_next, "prev": Key.media_previous,
}
for i in range(1, 13):
    KEYS[f"f{i}"] = getattr(Key, f"f{i}")

ALIASES = {
    "windows": "win", "wind": "win", "cmd": "win", "super": "win",
    "control": "ctrl", "escape": "esc", "return": "enter", "del": "delete",
    "pgup": "pageup", "pgdn": "pagedown", "plus": "=", "minus": "-",
}


def resolve(name):
    name = ALIASES.get(name, name)
    if name in KEYS:
        return KEYS[name]
    if len(name) == 1:
        return name
    return None


def hotkey(names):
    keys = [resolve(str(n).lower().strip()) for n in names]
    if not keys or None in keys:
        return
    for k in keys:
        kb.press(k)
    for k in reversed(keys):
        kb.release(k)


_monitor = None


def monitor():
    global _monitor
    if _monitor is None:
        if HAVE_SCREEN:
            with mss.mss() as sct:
                _monitor = dict(sct.monitors[1])
        elif os.name == "nt":
            try:
                import ctypes
                _monitor = {"left": 0, "top": 0,
                            "width": ctypes.windll.user32.GetSystemMetrics(0),
                            "height": ctypes.windll.user32.GetSystemMetrics(1)}
            except Exception:
                _monitor = {"left": 0, "top": 0, "width": 1920, "height": 1080}
        else:
            _monitor = {"left": 0, "top": 0, "width": 1920, "height": 1080}
    return _monitor


def move_abs(fx, fy):
    m = monitor()
    fx = min(1.0, max(0.0, float(fx)))
    fy = min(1.0, max(0.0, float(fy)))
    mouse.position = (int(m["left"] + fx * (m["width"] - 1)), int(m["top"] + fy * (m["height"] - 1)))


POWER = {
    "lock": "rundll32.exe user32.dll,LockWorkStation",
    "sleep": "rundll32.exe powrprof.dll,SetSuspendState 0,1,0",
    "restart": "shutdown /r /t 10",
    "shutdown": "shutdown /s /t 10",
    "cancel": "shutdown /a",
}
POWER_CONFIRM = {"sleep", "restart", "shutdown"}
_power_last = {}


def validate_power(d, now=None):
    """Validation pure d'une commande d'alimentation. Retourne (ok, erreur)."""
    action = d.get("a") if isinstance(d, dict) else None
    if action not in POWER:
        return False, "action inconnue"
    if action in POWER_CONFIRM and d.get("confirm") is not True:
        return False, "confirmation requise"
    now = time.monotonic() if now is None else now
    if action in POWER_CONFIRM and now - _power_last.get(action, -99) < 3:
        return False, "trop de demandes, réessaie dans quelques secondes"
    return True, ""


def clamp_int(value, lo, hi, default=0):
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


def clamp_float(value, lo, hi, default=0.0):
    try:
        return max(lo, min(hi, float(value)))
    except (TypeError, ValueError):
        return default


def valid_http_url(u):
    if not isinstance(u, str) or len(u) > 2048:
        return False
    try:
        parsed = urllib.parse.urlparse(u)
    except ValueError:
        return False
    return parsed.scheme in ("http", "https") and bool(parsed.netloc)


# ---------------- Presse-papiers PC ----------------
_clipboard_memory = {"text": ""}


def clipboard_hash(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def _win_clipboard_get():
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    CF_UNICODETEXT = 13
    user32.GetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalLock.restype = ctypes.c_void_p
    if not user32.OpenClipboard(None):
        raise OSError("presse-papiers occupé")
    try:
        if not user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            return ""
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ""
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return ""
        try:
            return ctypes.wstring_at(ptr)
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def _win_clipboard_set(text):
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x0002
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.restype = ctypes.c_void_p
    data = text.encode("utf-16-le") + b"\x00\x00"
    handle = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
    if not handle:
        raise OSError("allocation presse-papiers impossible")
    ptr = kernel32.GlobalLock(handle)
    if not ptr:
        kernel32.GlobalFree(handle)
        raise OSError("presse-papiers inaccessible")
    ctypes.memmove(ptr, data, len(data))
    kernel32.GlobalUnlock(handle)
    if not user32.OpenClipboard(None):
        kernel32.GlobalFree(handle)
        raise OSError("presse-papiers occupé")
    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(CF_UNICODETEXT, handle):
            kernel32.GlobalFree(handle)
            raise OSError("écriture presse-papiers refusée")
    finally:
        user32.CloseClipboard()


def clipboard_get():
    """(texte, backend). Hors Windows : mémoire du serveur (documenté, pas un faux succès système)."""
    if os.name == "nt":
        return _win_clipboard_get()[:MAX_CLIPBOARD], "windows"
    return _clipboard_memory["text"], "memory"


def clipboard_set(text):
    text = str(text)[:MAX_CLIPBOARD]
    if os.name == "nt":
        _win_clipboard_set(text)
        return "windows"
    _clipboard_memory["text"] = text
    return "memory"


# ---------------- Mode présentation ----------------
# Mapping pur et testable. "black"/"white" (touches B/W) ne fonctionnent
# que pendant un diaporama PowerPoint/Google Slides plein écran.
PRESENT_KEYS = {
    "next": ["pagedown"], "prev": ["pageup"],
    "first": ["ctrl", "home"], "last": ["ctrl", "end"],
    "black": ["b"], "white": ["w"],
    "start": ["f5"], "stop": ["esc"],
}


def presentation_keys(action):
    return list(PRESENT_KEYS.get(action, []))


class _LaserOverlay:
    """Point rouge toujours au premier plan (tkinter), gardé par try.

    Si tkinter est absent ou sans affichage, on retombe sur le curseur seul.
    """
    def __init__(self):
        self._queue = None
        self._failed = False
        self._lock = threading.Lock()

    def move(self, fx, fy):
        if self._failed:
            return False
        with self._lock:
            if self._queue is None:
                import queue
                self._queue = queue.Queue()
                threading.Thread(target=self._run, daemon=True).start()
        self._queue.put((fx, fy, time.monotonic()))
        return True

    def _run(self):
        try:
            import tkinter as tk
            root = tk.Tk()
            root.overrideredirect(True)
            root.attributes("-topmost", True)
            try:
                root.attributes("-transparentcolor", "white")
            except Exception:
                pass
            canvas = tk.Canvas(root, width=28, height=28, bg="white", highlightthickness=0)
            canvas.pack()
            canvas.create_oval(4, 4, 24, 24, fill="red", outline="darkred")
            root.withdraw()
            last_move = [0.0]

            def poll():
                try:
                    while True:
                        fx, fy, at = self._queue.get_nowait()
                        m = monitor()
                        root.geometry(f"+{int(m['left'] + fx * m['width']) - 14}"
                                      f"+{int(m['top'] + fy * m['height']) - 14}")
                        root.deiconify()
                        root.attributes("-topmost", True)
                        last_move[0] = at
                except Exception:
                    pass
                if last_move[0] and time.monotonic() - last_move[0] > 4:
                    root.withdraw()
                    last_move[0] = 0.0
                root.after(16, poll)
            poll()
            root.mainloop()
        except Exception:
            self._failed = True


laser = _LaserOverlay()


def handle(d):
    """Exécute une commande WS validée. Retourne un dict de résultat ou None."""
    if not isinstance(d, dict):
        return {"ok": False, "error": "commande invalide"}
    t = d.get("t")
    if t == "move":
        mouse.move(clamp_int(d.get("dx", 0), -500, 500), clamp_int(d.get("dy", 0), -500, 500))
    elif t == "abs":
        move_abs(clamp_float(d.get("x", 0), 0, 1), clamp_float(d.get("y", 0), 0, 1))
    elif t == "click":
        button = BUTTONS.get(d.get("b"))
        if button is None:
            return {"ok": False, "error": "bouton inconnu"}
        mouse.click(button, clamp_int(d.get("n", 1), 1, 3, 1))
    elif t in ("down", "up"):
        button = BUTTONS.get(d.get("b"))
        if button is None:
            return {"ok": False, "error": "bouton inconnu"}
        (mouse.press if t == "down" else mouse.release)(button)
    elif t == "scroll":
        mouse.scroll(0, clamp_int(d.get("dy", 0), -12, 12))
    elif t == "text":
        kb.type(str(d.get("s", ""))[:MAX_TEXT])
    elif t == "hotkey":
        keys = d.get("keys", [])
        if not isinstance(keys, list) or not (1 <= len(keys) <= 5):
            return {"ok": False, "error": "raccourci invalide"}
        names = [str(k).lower().strip()[:20] for k in keys]
        if any(resolve(n) is None for n in names):
            return {"ok": False, "error": "touche inconnue"}
        hotkey(names)
    elif t == "present":
        action = d.get("a")
        if action == "laser":
            fx = clamp_float(d.get("x", 0), 0, 1)
            fy = clamp_float(d.get("y", 0), 0, 1)
            move_abs(fx, fy)
            laser.move(fx, fy)
        elif action in PRESENT_KEYS:
            hotkey(presentation_keys(action))
        else:
            return {"ok": False, "error": "action de présentation inconnue"}
    elif t == "volume":
        direction = clamp_int(d.get("direction", 0), -1, 1)
        if os.name == "nt" and direction in (-1, 1):
            import ctypes
            vk = 0xAF if direction > 0 else 0xAE
            ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
            ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
        elif direction in (-1, 1):
            hotkey(["volup" if direction > 0 else "voldown"])
    elif t == "app":
        name = str(d.get("name", ""))[:120]
        entry = load_apps().get(name)  # le téléphone n'envoie qu'un nom, jamais une commande
        if isinstance(entry, dict) and entry.get("kind") in ("windows", "chrome_pwa"):
            shortcut = entry.get("shortcut")
            if shortcut and os.path.isfile(shortcut):
                os.startfile(shortcut)
            else:
                target = entry.get("target", "")
                args = entry.get("arguments", "")
                if target and os.path.isfile(target):
                    import shlex
                    subprocess.Popen([target] + shlex.split(args, posix=False), shell=False)
        else:
            cmd = app_command(name)
            if cmd:
                subprocess.Popen(cmd, shell=True)
            else:
                return {"ok": False, "error": "application inconnue"}
    elif t == "bs":
        for _ in range(clamp_int(d.get("n", 1), 0, 50, 1)):
            kb.press(Key.backspace)
            kb.release(Key.backspace)
    elif t == "power":
        ok, error = validate_power(d)
        if not ok:
            return {"ok": False, "error": error, "action": d.get("a")}
        if os.name != "nt":
            return {"ok": False, "error": "alimentation disponible sous Windows uniquement",
                    "action": d.get("a")}
        _power_last[d["a"]] = time.monotonic()
        subprocess.Popen(POWER[d["a"]], shell=True)
        return {"ok": True, "action": d["a"]}
    elif t == "url":
        u = str(d.get("u", ""))
        if not valid_http_url(u):
            return {"ok": False, "error": "adresse invalide (http/https uniquement)"}
        webbrowser.open(u)
    else:
        return {"ok": False, "error": "commande inconnue"}
    return {"ok": True}


# ---------------- Bureau à distance ----------------

_mss_local = threading.local()


def grab_jpeg(scale, quality):
    # mss réutilisé par thread (to_thread) : pas de recréation à chaque image.
    sct = getattr(_mss_local, "sct", None)
    if sct is None:
        sct = mss.mss()
        _mss_local.sct = sct
    mon = sct.monitors[1]
    shot = sct.grab(mon)
    img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    if scale < 1:
        img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.BILINEAR)
    # curseur dessiné à la main (mss ne le capture pas)
    x, y = mouse.position
    cx = (x - mon["left"]) * img.width / mon["width"]
    cy = (y - mon["top"]) * img.height / mon["height"]
    pts = [(cx, cy), (cx, cy + 15), (cx + 4, cy + 11), (cx + 7, cy + 18),
           (cx + 9, cy + 17), (cx + 6, cy + 10), (cx + 11, cy + 10)]
    ImageDraw.Draw(img).polygon(pts, fill="white", outline="black")
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


async def stream_screen(ws, cfg):
    loop = asyncio.get_running_loop()
    while not ws.closed:
        t0 = loop.time()
        try:
            data = await asyncio.to_thread(grab_jpeg, cfg["s"], cfg["q"])
            await ws.send_bytes(data)  # image suivante seulement quand celle-ci est partie
        except asyncio.CancelledError:
            raise
        except Exception as e:
            print("Erreur capture :", e)
            await asyncio.sleep(1)
        fps = clamp_int(cfg.get("fps", 10), 1, 30, 10)
        await asyncio.sleep(max(0.0, 1.0 / fps - (loop.time() - t0)))


# ---------------- WebSocket ----------------

async def ws_handler(request):
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=1 << 20)
    await ws.prepare(request)
    ok = False
    task, cfg = None, {"s": 0.5, "q": 55, "fps": 10}
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            try:
                d = json.loads(msg.data)
            except ValueError:
                continue
            if not ok:
                # Sans PIN (choix de Damien) : tout appareil du réseau local
                # qui choisit ce PC dans l'appli est accepté et reçoit un
                # jeton, réutilisé ensuite pour les API fichiers.
                if d.get("t") == "auth":
                    extra = {} if d.get("token") in TRUSTED else {"token": trust_new_device()}
                    ok = True
                    brightness = get_brightness()
                    info = server_info()
                    await ws.send_json({"t": "ok", "apps": apps_list(), "host": socket.gethostname(),
                                        "version": VERSION, "mac": info["mac"],
                                        "wol_available": info["wol_available"],
                                        "brightness": brightness,
                                        # Afficher le réglage dès que le module est disponible.
                                        # La lecture initiale peut échouer sur certains écrans Windows,
                                        # sans que cela signifie que l'écriture est impossible.
                                        "features": dict(FEATURES), **extra})
                else:
                    await ws.send_json({"t": "bad"})
                continue
            if d.get("t") == "brightness":
                if HAVE_BRIGHTNESS:
                    await asyncio.to_thread(set_brightness, d.get("value", 50))
                continue
            if d.get("t") == "screen":
                if not HAVE_SCREEN:
                    continue
                if d.get("on"):
                    cfg["s"] = min(1.0, max(0.2, float(d.get("s", 0.5))))
                    cfg["q"] = clamp_int(d.get("q", 55), 20, 90, 55)
                    cfg["fps"] = clamp_int(d.get("fps", 10), 1, 30, 10)
                    if task is None or task.done():
                        task = asyncio.create_task(stream_screen(ws, cfg))
                elif task:
                    task.cancel()
                    task = None
                continue
            try:
                # Commandes potentiellement lentes hors boucle d'événements ;
                # souris/clavier restent directs pour la latence du trackpad.
                if d.get("t") in ("text", "app", "power", "url"):
                    result = await asyncio.to_thread(handle, d)
                else:
                    result = handle(d)
                if isinstance(result, dict) and (not result.get("ok") or d.get("t") == "power"):
                    await ws.send_json({"t": "result", "cmd": d.get("t"), **result})
            except Exception as e:  # une commande ratée ne doit pas couper la session
                print("Erreur commande :", e)
    finally:
        if task:
            task.cancel()
    return ws


# ---------------- Fichiers (HTTP) ----------------

def check(request):
    token = request.headers.get("X-Token")
    if token not in TRUSTED:
        raise web.HTTPUnauthorized()


def drives():
    return [f"{c}:\\" for c in string.ascii_uppercase if os.path.exists(f"{c}:\\")]


async def api_apps(request):
    check(request)
    if request.method == "GET":
        force = request.query.get("force") == "1"
        available = await asyncio.to_thread(discover_apps, force)
        return web.json_response({"apps": apps_list(), "available": available})
    data = await request.json()
    apps = load_apps()
    action = data.get("action")
    if action == "add":
        candidate_id = str(data.get("id", ""))
        candidate = next((a for a in await asyncio.to_thread(discover_apps) if a["id"] == candidate_id), None)
        if not candidate:
            raise web.HTTPNotFound(text="Application introuvable")
        name = candidate["name"]
        if name in apps:
            base, n = name, 2
            while name in apps:
                name = f"{base} ({n})"
                n += 1
        apps[name] = {k: candidate[k] for k in ("id", "icon", "kind", "shortcut", "target", "arguments")}
        save_apps(apps)
    elif action == "toggle_favorite":
        name = str(data.get("name", ""))
        if name not in apps:
            raise web.HTTPNotFound()
        entry = apps[name]
        if isinstance(entry, str):
            entry = {"cmd": entry, "icon": "", "kind": "command", "id": name}
        entry["favorite"] = not bool(entry.get("favorite"))
        apps[name] = entry
        save_apps(apps)
    elif action == "remove":
        name = str(data.get("name", ""))
        if name not in apps:
            raise web.HTTPNotFound()
        del apps[name]
        save_apps(apps)
    elif action == "rename":
        old_name, new_name = str(data.get("name", "")), str(data.get("new_name", "")).strip()
        if old_name not in apps or not new_name or len(new_name) > 80:
            raise web.HTTPBadRequest(text="Nom invalide")
        if new_name != old_name and new_name in apps:
            raise web.HTTPConflict(text="Ce nom existe déjà")
        apps[new_name] = apps.pop(old_name)
        save_apps(apps)
    else:
        raise web.HTTPBadRequest(text="Action inconnue")
    return web.json_response({"apps": apps_list()})


async def api_ls(request):
    check(request)
    raw = request.query.get("path")
    if raw is None:
        raw = str(pathlib.Path.home())
    if raw == "":
        if os.name == "nt":
            items = [{"name": d, "path": d, "dir": True, "size": 0, "mtime": 0} for d in drives()]
            return web.json_response({"path": "", "parent": None, "items": items})
        raw = "/"
    p = pathlib.Path(raw).expanduser()
    if not p.is_dir():
        raise web.HTTPNotFound()
    items = []
    try:
        for e in os.scandir(p):
            try:
                isd = e.is_dir()
                st = e.stat()
                size = 0 if isd else st.st_size
                mtime = int(st.st_mtime)
            except OSError:
                continue
            items.append({"name": e.name, "path": str(pathlib.Path(e.path)), "dir": isd,
                          "size": size, "mtime": mtime})
    except PermissionError:
        raise web.HTTPForbidden()
    items.sort(key=lambda i: (not i["dir"], i["name"].lower()))
    if p.parent != p:
        parent = str(p.parent)
    else:
        parent = "" if os.name == "nt" else None
    return web.json_response({"path": str(p), "parent": parent, "items": items})


async def api_dl(request):
    check(request)
    p = pathlib.Path(request.query.get("path", ""))
    if not p.is_file():
        raise web.HTTPNotFound()
    return web.FileResponse(p, headers={
        "Content-Disposition": "attachment; filename*=UTF-8''" + __import__("urllib.parse").parse.quote(p.name)})


def unique(path):
    if not path.exists():
        return path
    n = 1
    while True:
        cand = path.with_name(f"{path.stem}_{n}{path.suffix}")
        if not cand.exists():
            return cand
        n += 1


def share_dir():
    """Dossier de réception des partages Android : Téléchargements/WiFiMouse."""
    base = pathlib.Path.home() / "Downloads"
    if not base.is_dir():
        base = pathlib.Path.home()
    dest = base / "WiFiMouse"
    dest.mkdir(parents=True, exist_ok=True)
    return dest


def open_path(p):
    if os.name == "nt":
        os.startfile(p)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(p)])
    else:
        subprocess.Popen(["xdg-open", str(p)])


async def api_up(request):
    check(request)
    raw = request.query.get("path", "")
    dest = pathlib.Path(raw).expanduser() if raw else share_dir()
    if not dest.is_dir():
        raise web.HTTPBadRequest()
    saved, paths = [], []
    reader = await request.multipart()
    async for part in reader:
        if not part.filename:
            continue
        target = unique(dest / pathlib.Path(part.filename).name)
        with open(target, "wb") as f:
            while True:
                chunk = await part.read_chunk(256 * 1024)
                if not chunk:
                    break
                f.write(chunk)
        saved.append(target.name)
        paths.append(str(target))
        if request.query.get("open") == "1":
            try:
                open_path(target)
            except OSError:
                pass
    return web.json_response({"saved": saved, "paths": paths, "dir": str(dest)})


async def api_open(request):
    check(request)
    d = await request.json()
    p = pathlib.Path(str(d.get("path", "")))
    if not p.exists():
        raise web.HTTPNotFound()
    open_path(p)
    return web.json_response({"ok": True})


# ---------------- Presse-papiers / appairage / partage ----------------

async def api_pair(request):
    """Émet un jeton pour l'appli Android native (partage, presse-papiers).

    Même modèle de confiance que le WebSocket, sans PIN : tout appareil du
    réseau local peut obtenir un jeton. Réseau de confiance uniquement.
    """
    return web.json_response({"token": trust_new_device(), "name": socket.gethostname(),
                              "version": VERSION})


async def api_clipboard(request):
    check(request)
    if request.method == "GET":
        try:
            text, backend = await asyncio.to_thread(clipboard_get)
        except OSError as e:
            raise web.HTTPServiceUnavailable(text=str(e))
        return web.json_response({"text": text, "hash": clipboard_hash(text), "backend": backend})
    data = await request.json()
    text = str(data.get("text", ""))
    if len(text) > MAX_CLIPBOARD:
        raise web.HTTPRequestEntityTooLarge(text="texte trop long")
    # Anti-doublon : ne pas réécrire un contenu identique (boucles de copie).
    try:
        current, _ = await asyncio.to_thread(clipboard_get)
    except OSError:
        current = None
    if current is not None and clipboard_hash(current) == clipboard_hash(text):
        return web.json_response({"ok": True, "hash": clipboard_hash(text), "unchanged": True})
    try:
        backend = await asyncio.to_thread(clipboard_set, text)
    except OSError as e:
        raise web.HTTPServiceUnavailable(text=str(e))
    return web.json_response({"ok": True, "hash": clipboard_hash(text), "backend": backend})


async def api_share(request):
    """Reçoit un texte/lien partagé depuis Android."""
    check(request)
    data = await request.json()
    text = str(data.get("text", ""))[:MAX_CLIPBOARD]
    action = str(data.get("action", "clipboard"))
    if action == "prepare":
        return web.json_response({"ok": True, "dir": str(share_dir())})
    if not text.strip():
        raise web.HTTPBadRequest(text="contenu vide")
    if action == "clipboard":
        await asyncio.to_thread(clipboard_set, text)
        return web.json_response({"ok": True, "action": action})
    if action == "open":
        if valid_http_url(text.strip()):
            await asyncio.to_thread(webbrowser.open, text.strip())
        else:
            await asyncio.to_thread(clipboard_set, text)
        return web.json_response({"ok": True, "action": action})
    if action == "save":
        dest = share_dir()
        name = "partage-" + time.strftime("%Y%m%d-%H%M%S") + ".txt"
        target = unique(dest / name)
        target.write_text(text, encoding="utf-8")
        return web.json_response({"ok": True, "action": action, "path": str(target)})
    raise web.HTTPBadRequest(text="action inconnue")


# ---------------- Opérations fichiers ----------------

def sanitize_name(name):
    name = str(name or "").strip()
    if not name or name in (".", "..") or len(name) > 120:
        return None
    if "/" in name or "\\" in name or "\x00" in name:
        return None
    return name


def is_protected_path(p):
    """Chemins qu'on refuse de renommer/supprimer : racines, home, serveur."""
    try:
        p = pathlib.Path(p).expanduser().resolve()
    except OSError:
        return True
    home = pathlib.Path.home().resolve()
    if p == home or p == ROOT.resolve() or p.parent == p:
        return True
    if os.name == "nt" and len(p.parts) <= 1:
        return True
    if p.parent in (SERVER_DIR.resolve(), WEB.resolve()) and p.name in (
            "server.py", "index.html", "trusted.json", "apps.json", "requirements.txt"):
        return True
    return False


async def api_file(request):
    check(request)
    data = await request.json()
    action = str(data.get("action", ""))
    p = pathlib.Path(str(data.get("path", ""))).expanduser()
    if action == "mkdir":
        name = sanitize_name(data.get("name"))
        if not name or not p.is_dir():
            raise web.HTTPBadRequest(text="dossier ou nom invalide")
        target = p / name
        if target.exists():
            raise web.HTTPConflict(text="existe déjà")
        target.mkdir()
        return web.json_response({"ok": True, "path": str(target)})
    if not p.exists():
        raise web.HTTPNotFound()
    if is_protected_path(p):
        raise web.HTTPForbidden(text="chemin protégé")
    if action == "rename":
        name = sanitize_name(data.get("name"))
        if not name:
            raise web.HTTPBadRequest(text="nom invalide")
        target = p.with_name(name)
        if target.exists() and target != p:
            raise web.HTTPConflict(text="existe déjà")
        p.rename(target)
        return web.json_response({"ok": True, "path": str(target)})
    if action == "delete":
        if data.get("confirm") is not True:
            raise web.HTTPBadRequest(text="confirmation requise")
        if p.is_dir():
            await asyncio.to_thread(shutil.rmtree, p)
        else:
            p.unlink()
        return web.json_response({"ok": True})
    raise web.HTTPBadRequest(text="action inconnue")


async def api_search(request):
    check(request)
    raw = request.query.get("path") or str(pathlib.Path.home())
    query = (request.query.get("q") or "").strip().casefold()
    if not query:
        raise web.HTTPBadRequest(text="recherche vide")
    root = pathlib.Path(raw).expanduser()
    if not root.is_dir():
        raise web.HTTPNotFound()

    def search():
        found, deadline = [], time.monotonic() + 5
        stack = [(root, 0)]
        while stack and len(found) < 100 and time.monotonic() < deadline:
            current, depth = stack.pop()
            try:
                entries = list(os.scandir(current))
            except OSError:
                continue
            for e in entries:
                try:
                    isd = e.is_dir(follow_symlinks=False)
                except OSError:
                    continue
                if query in e.name.casefold():
                    try:
                        st = e.stat()
                        found.append({"name": e.name, "path": str(pathlib.Path(e.path)),
                                      "dir": isd, "size": 0 if isd else st.st_size,
                                      "mtime": int(st.st_mtime)})
                    except OSError:
                        pass
                    if len(found) >= 100:
                        break
                if isd and depth < 4 and not e.is_symlink():
                    stack.append((pathlib.Path(e.path), depth + 1))
        found.sort(key=lambda i: (not i["dir"], i["name"].casefold()))
        return found

    items = await asyncio.to_thread(search)
    return web.json_response({"path": str(root), "items": items, "truncated": len(items) >= 100})



# ---------------- Mise à jour du serveur (GitHub Releases) ----------------
# Ne touche jamais à trusted.json, apps.json, logs/ ni aux configurations.
UPDATE_ALLOW_FILES = {
    "server/server.py", "web/index.html", "README.md", "CHANGELOG.md",
    "MUSE.md", "server/requirements.txt", "web/manifest.webmanifest",
    "web/sw.js", "server/start.bat", "server/start_hidden.vbs",
    "server/trusted.example.json", "web/icon-192.png",
    "web/icon-512.png", "web/icon-maskable.png", ".gitignore",
}
UPDATE_ALLOW_PREFIXES = ("android/", "tests/")
UPDATE_PROTECTED = {"server/trusted.json", "server/apps.json"}


def parse_version(v):
    """'v0.4.1' -> (0,4,1). Retourne () si illisible."""
    m = re.match(r"^v?(\d+)(?:\.(\d+))?(?:\.(\d+))?", str(v or "").strip())
    if not m:
        return ()
    return tuple(int(x or 0) for x in m.groups())


def version_newer(candidate, current=VERSION):
    c, cur = parse_version(candidate), parse_version(current)
    return bool(c and cur and c > cur)


def select_release_asset(release):
    """Choisit l'asset zip d'une release, sinon le zipball GitHub."""
    assets = release.get("assets") or []
    zips = [a for a in assets if str(a.get("name", "")).lower().endswith(".zip")
            and a.get("browser_download_url")]
    for a in zips:
        if "wifimouse" in a["name"].lower() or "server" in a["name"].lower():
            return a
    if zips:
        return zips[0]
    if release.get("zipball_url"):
        return {"name": "source.zip", "browser_download_url": release["zipball_url"]}
    return None


def _update_allowed(rel):
    rel = rel.replace("\\", "/").lstrip("/")
    if not rel or rel in UPDATE_PROTECTED or rel.startswith("server/logs/") or rel.startswith("server/backup/"):
        return False
    if rel in UPDATE_ALLOW_FILES:
        return True
    if rel.startswith(UPDATE_ALLOW_PREFIXES) and "/build/" not in rel and not rel.endswith(".apk"):
        return True
    return False


def _zip_relpath(name):
    """Normalise un membre de zip (retire le dossier racine des zipballs)."""
    parts = [x for x in str(name).replace("\\", "/").split("/") if x not in ("", ".")]
    if not parts or ".." in parts:
        return None
    rel = "/".join(parts)
    if _update_allowed(rel):
        return rel
    if len(parts) > 1 and _update_allowed("/".join(parts[1:])):
        return "/".join(parts[1:])
    return None


def backup_current(root=ROOT, stamp=None):
    """Sauvegarde horodatée des fichiers remplaçables (hors config/données)."""
    root = pathlib.Path(root)
    stamp = stamp or time.strftime("%Y%m%d-%H%M%S")
    dest = root / "server" / "backup" / stamp
    dest.mkdir(parents=True, exist_ok=True)
    saved = []
    candidates = list(UPDATE_ALLOW_FILES)
    for prefix in UPDATE_ALLOW_PREFIXES:
        base = root / prefix.rstrip("/")
        if base.is_dir():
            candidates += [str(f.relative_to(root)).replace(os.sep, "/")
                           for f in base.rglob("*") if f.is_file() and _update_allowed(
                               str(f.relative_to(root)).replace(os.sep, "/"))]
    for rel in candidates:
        src = root / rel
        if src.is_file():
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, target)
            saved.append(rel)
    (dest / "backup.json").write_text(json.dumps(
        {"version": VERSION, "created": stamp, "files": saved}, indent=2), encoding="utf-8")
    return dest


def latest_backup(root=ROOT):
    base = pathlib.Path(root) / "server" / "backup"
    if not base.is_dir():
        return None
    dirs = sorted([d for d in base.iterdir() if d.is_dir()], key=lambda d: d.name)
    return dirs[-1] if dirs else None


def restore_backup(backup_dir, root=ROOT):
    backup_dir, root = pathlib.Path(backup_dir), pathlib.Path(root)
    restored = []
    for src in backup_dir.rglob("*"):
        if not src.is_file() or src.name == "backup.json":
            continue
        rel = str(src.relative_to(backup_dir)).replace(os.sep, "/")
        if not _update_allowed(rel):
            continue
        target = root / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, target)
        restored.append(rel)
    return restored


def apply_update_zip(data, root=ROOT):
    """Applique un zip de mise à jour. Sauvegarde d'abord, rollback si erreur.

    Retourne (fichiers mis à jour, dossier de sauvegarde).
    N'écrase jamais trusted.json / apps.json / logs/.
    """
    import io as _io
    import tempfile
    import zipfile
    root = pathlib.Path(root)
    try:
        archive = zipfile.ZipFile(_io.BytesIO(data))
    except zipfile.BadZipFile as e:
        raise ValueError("archive de mise à jour illisible") from e
    members = {}
    for info in archive.infolist():
        if info.is_dir():
            continue
        rel = _zip_relpath(info.filename)
        if rel:
            # Anti zip-slip : la cible résolue doit rester dans root.
            target = (root / rel).resolve()
            if root.resolve() not in target.parents and target != root.resolve():
                raise ValueError("chemin dangereux dans l'archive : " + info.filename)
            members[rel] = info
    if "server/server.py" not in members and "web/index.html" not in members:
        raise ValueError("archive sans server/server.py ni web/index.html : mise à jour refusée")
    # Contrôle syntaxe du nouveau serveur avant de toucher à l'existant.
    if "server/server.py" in members:
        try:
            compile(archive.read(members["server/server.py"]).decode("utf-8"), "server/server.py", "exec")
        except (SyntaxError, UnicodeDecodeError) as e:
            raise ValueError("nouveau server.py invalide, mise à jour refusée") from e
    backup = backup_current(root)
    updated = []
    try:
        with tempfile.TemporaryDirectory(dir=str(root), prefix=".update-tmp-") as tmp:
            staging = pathlib.Path(tmp)
            for rel, info in members.items():
                target = staging / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(archive.read(info))
            for rel in members:
                target = root / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(staging / rel, target)
                updated.append(rel)
    except Exception:
        restore_backup(backup, root)  # rollback automatique
        raise
    return updated, backup


def _github_latest_release():
    import urllib.request
    req = urllib.request.Request(
        f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": "WiFiMouse/" + VERSION})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        code = getattr(e, "code", None)
        if code == 404:
            return None
        raise


def _download(url, limit=50 * 1024 * 1024):
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "WiFiMouse/" + VERSION})
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read(limit + 1)
    if len(data) > limit:
        raise ValueError("archive trop volumineuse")
    return data


def _schedule_restart():
    """Redémarre le serveur après la réponse HTTP (différé, détaché)."""
    def restart():
        time.sleep(1.5)
        try:
            helper = ("import time,subprocess,sys,os;"
                      "time.sleep(2);"
                      "subprocess.Popen([sys.executable, sys.argv[1]], cwd=sys.argv[2])")
            subprocess.Popen([sys.executable, "-c", helper, str(SERVER_DIR / "server.py"), str(ROOT)],
                             cwd=str(ROOT))
        finally:
            os._exit(0)
    threading.Thread(target=restart, daemon=True).start()


# ---------------- Mise à jour automatique (chaque commit sur main) ----------------
# Le serveur suit la branche main du repo : au démarrage puis toutes les
# heures, il compare le dernier commit GitHub à celui installé. S'il a
# changé, il télécharge l'archive du commit, l'applique avec la même
# sauvegarde/protection que la mise à jour manuelle, puis redémarre.
# trusted.json et apps.json ne sont jamais écrasés. Désactivable avec la
# variable d'environnement WIFIMOUSE_AUTO_UPDATE=0.
AUTO_UPDATE_INTERVAL = 3600  # secondes entre deux vérifications
INSTALLED_COMMIT_FILE = SERVER_DIR / ".installed-commit"


def _github_main_commit():
    import urllib.request
    req = urllib.request.Request(
        f"https://api.github.com/repos/{GITHUB_REPO}/commits/main",
        headers={"Accept": "application/vnd.github+json",
                 "User-Agent": "WiFiMouse/" + VERSION})
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    sha = str(data.get("sha") or "")
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise ValueError("réponse GitHub illisible (sha absent)")
    return sha


def installed_commit(path=INSTALLED_COMMIT_FILE):
    try:
        sha = pathlib.Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return sha if re.fullmatch(r"[0-9a-f]{40}", sha) else None


def auto_update_once(fetch_commit=_github_main_commit, download=_download,
                     apply_zip=apply_update_zip, state_file=INSTALLED_COMMIT_FILE):
    """Une vérification. Retourne (action, sha) :
    "initialise" premier lancement, on note le commit sans rien appliquer ;
    "a-jour" rien à faire ; "mis-a-jour" archive appliquée, redémarrage requis.
    """
    sha = fetch_commit()
    current = installed_commit(state_file)
    if current is None:
        pathlib.Path(state_file).write_text(sha + "\n", encoding="utf-8")
        return ("initialise", sha)
    if current == sha:
        return ("a-jour", sha)
    blob = download(f"https://codeload.github.com/{GITHUB_REPO}/zip/{sha}")
    apply_zip(blob)
    pathlib.Path(state_file).write_text(sha + "\n", encoding="utf-8")
    return ("mis-a-jour", sha)


def auto_update_loop(interval=AUTO_UPDATE_INTERVAL):
    while True:
        try:
            action, sha = auto_update_once()
            if action == "mis-a-jour":
                print(f"Mise à jour automatique installée (commit {sha[:7]}), redémarrage…")
                _schedule_restart()
                return
        except Exception as e:  # hors ligne, GitHub injoignable, archive refusée…
            print(f"Mise à jour automatique : vérification impossible ({e}), nouvel essai dans {interval // 60} min.")
        time.sleep(interval)


async def api_update_check(request):
    check(request)
    try:
        release = await asyncio.to_thread(_github_latest_release)
    except Exception as e:
        raise web.HTTPBadGateway(text="GitHub injoignable : " + str(e))
    if not release:
        return web.json_response({"current": VERSION, "latest": None, "available": False,
                                  "message": "Aucune GitHub Release publiée pour le moment."})
    tag = release.get("tag_name", "")
    asset = select_release_asset(release)
    return web.json_response({
        "current": VERSION, "latest": tag, "available": version_newer(tag),
        "name": release.get("name") or tag, "notes": (release.get("body") or "")[:2000],
        "asset": asset.get("name") if asset else None,
        "url": release.get("html_url")})


async def api_update_apply(request):
    check(request)
    data = await request.json() if request.can_read_body else {}
    if data.get("confirm") is not True:
        raise web.HTTPBadRequest(text="confirmation requise")
    try:
        release = await asyncio.to_thread(_github_latest_release)
    except Exception as e:
        raise web.HTTPBadGateway(text="GitHub injoignable : " + str(e))
    if not release or not version_newer(release.get("tag_name", "")):
        return web.json_response({"ok": False, "message": "Aucune version plus récente."})
    asset = select_release_asset(release)
    if not asset:
        raise web.HTTPBadGateway(text="Release sans archive téléchargeable")
    try:
        blob = await asyncio.to_thread(_download, asset["browser_download_url"])
        digest = str(asset.get("digest") or "")
        if digest.startswith("sha256:"):
            actual = hashlib.sha256(blob).hexdigest()
            if actual != digest.split(":", 1)[1].lower():
                raise ValueError("empreinte SHA-256 incorrecte, mise à jour refusée")
        updated, backup = await asyncio.to_thread(apply_update_zip, blob)
    except ValueError as e:
        raise web.HTTPBadRequest(text=str(e))
    except Exception as e:
        raise web.HTTPBadGateway(text="Échec de la mise à jour : " + str(e))
    _schedule_restart()
    return web.json_response({"ok": True, "version": release.get("tag_name"),
                              "updated": updated, "backup": str(backup),
                              "message": "Mise à jour installée, redémarrage du serveur…"})


async def api_update_rollback(request):
    check(request)
    data = await request.json() if request.can_read_body else {}
    if data.get("confirm") is not True:
        raise web.HTTPBadRequest(text="confirmation requise")
    backup = latest_backup()
    if not backup:
        raise web.HTTPNotFound(text="Aucune sauvegarde disponible")
    restored = await asyncio.to_thread(restore_backup, backup)
    _schedule_restart()
    return web.json_response({"ok": True, "backup": str(backup), "restored": restored,
                              "message": "Version précédente restaurée, redémarrage…"})


STATIC = {
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/sw.js": ("sw.js", "application/javascript"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
    "/icon-maskable.png": ("icon-maskable.png", "image/png"),
}


def static_handler(fname, ctype):
    async def handler(request):
        p = WEB / fname
        if not p.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(p, headers={"Content-Type": ctype, "Cache-Control": "no-cache"})
    return handler


async def index(request):
    return web.FileResponse(WEB / "index.html", headers={"Cache-Control": "no-cache"})


def local_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


DISCOVERY_REQUEST = b"WIFIMOUSE_DISCOVER_V1"


def discovery_reply():
    return json.dumps(server_info()).encode()


def discovery_loop():
    """Répond aux recherches de l'appli téléphone (broadcast UDP local).

    C'est ce qui remplace la saisie d'IP : même si l'adresse du PC change,
    l'appli le retrouve et le propose dans « Appareils disponibles ».
    """
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind(("0.0.0.0", DISCOVERY_PORT))
    except OSError as e:
        print("Découverte réseau indisponible :", e)
        return
    while True:
        try:
            data, addr = sock.recvfrom(1024)
            if data.strip() == DISCOVERY_REQUEST:
                sock.sendto(discovery_reply(), addr)
        except OSError:
            return


async def api_info(request):
    return web.json_response(server_info())


def make_app():
    """Application aiohttp (factorisée pour les tests)."""
    application = web.Application(client_max_size=2 * 1024 * 1024 * 1024)
    application.add_routes([
        web.get("/", index),
        web.get("/ws", ws_handler),
        web.get("/api/info", api_info),
        web.get("/api/apps", api_apps),
        web.post("/api/apps", api_apps),
        web.get("/api/ls", api_ls),
        web.get("/api/dl", api_dl),
        web.post("/api/up", api_up),
        web.post("/api/open", api_open),
        web.post("/api/pair", api_pair),
        web.get("/api/clipboard", api_clipboard),
        web.post("/api/clipboard", api_clipboard),
        web.post("/api/share", api_share),
        web.post("/api/file", api_file),
        web.get("/api/search", api_search),
        web.get("/api/update/check", api_update_check),
        web.post("/api/update/apply", api_update_apply),
        web.post("/api/update/rollback", api_update_rollback),
        *[web.get(path, static_handler(f, c)) for path, (f, c) in STATIC.items()],
    ])
    return application


app = make_app()

if __name__ == "__main__":
    load_apps()
    print("=" * 44)
    print(f"  Adresse : http://{local_ip()}:{PORT}")
    print("  Ouvre l'appli WiFiMouse sur le téléphone et choisis ce PC dans la liste.")
    if not HAVE_BRIGHTNESS:
        print("  Réglage luminosité indisponible : pip install screen-brightness-control")
    if not HAVE_SCREEN:
        print("  Bureau à distance désactivé : pip install mss pillow")
    print("=" * 44)
    threading.Thread(target=discovery_loop, daemon=True).start()
    if os.environ.get("WIFIMOUSE_AUTO_UPDATE", "1") != "0":
        threading.Thread(target=auto_update_loop, daemon=True).start()
        print("  Mise à jour automatique : suit chaque commit de main sur GitHub.")
    try:
        web.run_app(app, host="0.0.0.0", port=PORT, print=None)
    except OSError as e:
        # Port déjà pris (10048 sous Windows, 98 sous Linux) : un autre
        # WiFiMouse tourne déjà, probablement le lancement automatique.
        # Ce n'est pas un plantage : le dire clairement au lieu d'un traceback,
        if e.errno not in (98, 10048):
            raise
        print(f"WiFiMouse tourne déjà sur le port {PORT} : cette fenêtre peut être fermée.")
        print("Sur le téléphone, choisis ce PC dans la liste des appareils disponibles.")
