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

VERSION = "0.4.19"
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
FEATURES = {"screen": HAVE_SCREEN, "brightness": HAVE_BRIGHTNESS, "input": HAVE_INPUT,
            "power": os.name == "nt",
            "update": True, "files": True, "apps": True, "volume": os.name == "nt"}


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
    """Détecte les applis Windows : raccourcis (dont PWA Chrome) + menu Démarrer complet.

    Get-StartApps donne la même liste que la recherche Windows, applis du
    Microsoft Store comprises, là où les seuls raccourcis .lnk les rataient.
    """
    if os.name != "nt":
        return []
    script = r'''
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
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
$startApps = @(Get-StartApps | ForEach-Object { [pscustomobject]@{ name = $_.Name; appid = $_.AppID } })
[pscustomobject]@{ shortcuts = @($items); startapps = $startApps } | ConvertTo-Json -Compress -Depth 3
'''
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)
        )
        if result.returncode != 0 or not result.stdout.strip():
            print("Détection des applis : PowerShell a échoué",
                  (result.stderr or "").strip()[:300], flush=True)
            return []
        data = json.loads(result.stdout)
        rows = data.get("shortcuts") or [] if isinstance(data, dict) else data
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
        known = {a["name"].casefold() for a in found}
        start_rows = data.get("startapps") or [] if isinstance(data, dict) else []
        if isinstance(start_rows, dict):
            start_rows = [start_rows]
        for row in start_rows:
            name = str(row.get("name") or "").strip()
            appid = str(row.get("appid") or "").strip()
            if not name or not appid or name.casefold() in known:
                continue
            if name.lower() in {"uninstall", "readme"}:
                continue
            known.add(name.casefold())
            found.append({
                "id": hashlib.sha256(("startapp|" + appid).encode("utf-8")).hexdigest()[:20],
                "name": name, "icon": "🖥️", "kind": "startapp",
                "shortcut": "", "target": "", "arguments": "", "appid": appid,
            })
        return sorted(found, key=lambda a: a["name"].casefold())
    except (OSError, subprocess.SubprocessError, ValueError, json.JSONDecodeError) as exc:
        print("Détection des applis impossible :", exc, flush=True)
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


_gamma_original = None
_last_brightness = None  # dernière valeur demandée, négative si mode Dimmer


def _set_gamma_scale(scale):
    """Assombrit l'écran par logiciel (rampe gamma Windows), façon Dimmer.

    scale 1.0 = normal, 0.2 = très sombre. La rampe d'origine est gardée
    pour être restaurée dès que scale revient à 1.
    """
    global _gamma_original
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        hdc = user32.GetDC(None)
        if not hdc:
            return False
        try:
            ramp_type = wintypes.WORD * 768
            if _gamma_original is None:
                original = ramp_type()
                if gdi32.GetDeviceGammaRamp(hdc, ctypes.byref(original)):
                    _gamma_original = list(original)
            if scale >= 0.999:
                if _gamma_original is not None:
                    ramp = ramp_type(*_gamma_original)
                    return bool(gdi32.SetDeviceGammaRamp(hdc, ctypes.byref(ramp)))
                return True
            base = _gamma_original or [i * 257 for i in range(256)] * 3
            ramp = ramp_type(*[max(0, min(65535, int(v * scale))) for v in base])
            return bool(gdi32.SetDeviceGammaRamp(hdc, ctypes.byref(ramp)))
        finally:
            user32.ReleaseDC(None, hdc)
    except Exception as e:
        print("Erreur assombrissement logiciel :", e)
        return False


def set_brightness(value):
    """0 à 100 : luminosité matérielle. En dessous de 0 (jusqu'à -80) :
    matériel au minimum + assombrissement logiciel façon Dimmer."""
    global _last_brightness
    value = max(-80, min(100, int(value)))
    _last_brightness = value
    ok = True
    if HAVE_BRIGHTNESS:
        try:
            sbc.set_brightness(max(0, value), display=0)
        except Exception as e:
            print("Erreur luminosité :", e)
            ok = False
    scale = 1.0 if value >= 0 else (100 + value) / 100
    return _set_gamma_scale(scale) and ok

def _endpoint_volume():
    """Interface COM IAudioEndpointVolume du haut-parleur par défaut (Windows)."""
    import ctypes
    from ctypes import POINTER, byref, c_float, c_int, c_void_p
    from ctypes.wintypes import DWORD

    class GUID(ctypes.Structure):
        _fields_ = [("Data1", DWORD), ("Data2", ctypes.c_ushort),
                    ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]

    def guid(text):
        parts = text.strip("{}").split("-")
        data4 = bytes.fromhex(parts[3] + parts[4])
        return GUID(int(parts[0], 16), int(parts[1], 16), int(parts[2], 16),
                    (ctypes.c_ubyte * 8)(*data4))

    ole32 = ctypes.windll.ole32
    # MTA : les appels viennent de threads de travail, pas du thread principal.
    ole32.CoInitializeEx(None, 0x0)
    enumerator = c_void_p()
    hr = ole32.CoCreateInstance(
        byref(guid("{BCDE0395-E52F-467C-8E3D-C54329A3E}")), None, 23,
        byref(guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")), byref(enumerator))
    if hr != 0 or not enumerator:
        print("Volume COM : CoCreateInstance hr=", hex(hr & 0xFFFFFFFF), flush=True)
        return None

    def method(obj, index, restype, *argtypes):
        vtable = ctypes.cast(obj, POINTER(POINTER(c_void_p))).contents
        proto = ctypes.WINFUNCTYPE(restype, c_void_p, *argtypes)
        return proto(vtable[index])

    device = c_void_p()
    # IMMDeviceEnumerator::GetDefaultAudioEndpoint(eRender=0, eMultimedia=1)
    hr = method(enumerator, 4, c_int, c_int, c_int, POINTER(c_void_p))(enumerator, 0, 1, byref(device))
    if hr != 0:
        print("Volume COM : GetDefaultAudioEndpoint hr=", hex(hr & 0xFFFFFFFF), flush=True)
        return None
    volume = c_void_p()
    # IMMDevice::Activate(IID_IAudioEndpointVolume, CLSCTX_ALL=23, NULL)
    hr = method(device, 3, c_int, POINTER(GUID), DWORD, c_void_p, POINTER(c_void_p))(
            device, byref(guid("{5CDF2C82-841E-4546-9722-0CF74078229A}")), 23, None, byref(volume))
    if hr != 0:
        print("Volume COM : Activate hr=", hex(hr & 0xFFFFFFFF), flush=True)
        return None
    return volume, method


_last_volume = None  # dernier niveau connu, pour le repli touches volume


def get_volume():
    """Volume principal du PC en pourcentage (0-100), ou None si indisponible."""
    if os.name != "nt":
        return None
    try:
        import ctypes
        from ctypes import byref, c_float, c_int, c_void_p
        found = _endpoint_volume()
        if not found:
            return None
        volume, method = found
        level = c_float()
        # IAudioEndpointVolume::GetMasterVolumeLevelScalar
        if method(volume, 9, c_int, POINTER(c_float))(volume, byref(level)) != 0:
            return None
        global _last_volume
        _last_volume = max(0, min(100, round(level.value * 100)))
        return _last_volume
    except Exception as exc:
        print("Lecture du volume impossible :", exc, flush=True)
        return None


def set_volume(value):
    """Règle le volume principal du PC (0-100 %) ; renvoie le niveau appliqué.

    D'abord le réglage exact Windows (COM). Si celui-ci échoue sur ce PC,
    repli sur les touches volume, en ne pressant que l'écart entre le
    niveau actuel et le niveau demandé (pas de 2 %) : pas de passage par
    zéro, donc pas de coupure du son.
    """
    if os.name != "nt":
        return None
    level = max(0, min(100, int(value)))
    try:
        from ctypes import POINTER, c_float, c_int, c_void_p
        found = _endpoint_volume()
        if found:
            volume, method = found
            # IAudioEndpointVolume::SetMasterVolumeLevelScalar(niveau, contexte)
            if method(volume, 7, c_int, c_float, c_void_p)(volume, level / 100.0, None) == 0:
                global _last_volume
                _last_volume = level
                return level
        print("Réglage exact du volume refusé, repli sur les touches volume", flush=True)
    except Exception as exc:
        print("Réglage exact du volume impossible :", exc, flush=True)
    try:
        import ctypes
        import time as _time
        def tap(vk):
            ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
            ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
            _time.sleep(0.01)
        current = get_volume()
        if current is None:
            current = _last_volume
        if current is None:
            # Niveau actuel inconnu : seul cas où l'on repart de zéro.
            for _ in range(50):
                tap(0xAE)  # volume -
            current = 0
        steps = round((level - current) / 2)
        for _ in range(abs(steps)):
            tap(0xAF if steps > 0 else 0xAE)
        applied = max(0, min(100, current + steps * 2))
        globals()["_last_volume"] = applied
        return applied
    except Exception as exc:
        print("Réglage du volume impossible :", exc, flush=True)
        return None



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
    elif t == "volume":
        direction = clamp_int(d.get("direction", 0), -1, 1)
        if os.name == "nt" and direction in (-1, 1):
            import ctypes
            vk = 0xAF if direction > 0 else 0xAE
            ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
            ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
        elif direction in (-1, 1):
            hotkey(["volup" if direction > 0 else "voldown"])
        if direction in (-1, 1):
            # Renvoyer le nouveau niveau pour que la barre du téléphone suive.
            level = get_volume()
            if level is None and _last_volume is not None:
                level = max(0, min(100, _last_volume + direction * 2))
                globals()["_last_volume"] = level
            if level is not None:
                return {"ok": True, "volume": level}
    elif t == "app":
        name = str(d.get("name", ""))[:120]
        entry = load_apps().get(name)  # le téléphone n'envoie qu'un nom, jamais une commande
        if isinstance(entry, dict) and entry.get("kind") == "startapp" and entry.get("appid"):
            subprocess.Popen(["explorer.exe", "shell:AppsFolder\\" + str(entry["appid"])], shell=False)
        elif isinstance(entry, dict) and entry.get("kind") in ("windows", "chrome_pwa"):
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

async def sync_loop(ws):
    """Renvoie au téléphone le volume et la luminosité quand ils changent
    sur le PC (touches du clavier, réglages Windows...)."""
    last_volume = None
    last_brightness = None
    while not ws.closed:
        await asyncio.sleep(1)
        try:
            volume = await asyncio.to_thread(get_volume)
            if volume is not None and volume != last_volume:
                last_volume = volume
                await ws.send_json({"t": "volume", "volume": volume})
            brightness = await asyncio.to_thread(get_brightness)
            if brightness is not None and brightness != last_brightness:
                last_brightness = brightness
                if _last_brightness is not None and _last_brightness < 0 and brightness == 0:
                    continue  # mode Dimmer : garder la valeur négative côté téléphone
                if _last_brightness is not None and _last_brightness < 0 and brightness > 0:
                    await asyncio.to_thread(set_brightness, brightness)  # sort du Dimmer
                await ws.send_json({"t": "brightness", "brightness": brightness})
        except asyncio.CancelledError:
            raise
        except Exception:
            pass


async def ws_handler(request):
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=1 << 20)
    await ws.prepare(request)
    ok = False
    task, sync_task, cfg = None, None, {"s": 0.5, "q": 55, "fps": 10}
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
                    volume = await asyncio.to_thread(get_volume)
                    info = server_info()
                    await ws.send_json({"t": "ok", "apps": apps_list(), "host": socket.gethostname(),
                                        "version": VERSION, "mac": info["mac"],
                                        "wol_available": info["wol_available"],
                                        "brightness": brightness, "volume": volume,
                                        # Afficher le réglage dès que le module est disponible.
                                        # La lecture initiale peut échouer sur certains écrans Windows,
                                        # sans que cela signifie que l'écriture est impossible.
                                        "features": dict(FEATURES), **extra})
                    if sync_task is None or sync_task.done():
                        sync_task = asyncio.create_task(sync_loop(ws))
                else:
                    await ws.send_json({"t": "bad"})
                continue
            if d.get("t") == "volume_set":
                applied = await asyncio.to_thread(set_volume, clamp_int(d.get("value", 50), 0, 100))
                if applied is not None:
                    await ws.send_json({"t": "volume", "volume": applied})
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
                if isinstance(result, dict) and d.get("t") == "volume" and result.get("volume") is not None:
                    await ws.send_json({"t": "volume", "volume": result["volume"]})
                elif isinstance(result, dict) and (not result.get("ok") or d.get("t") == "power"):
                    await ws.send_json({"t": "result", "cmd": d.get("t"), **result})
            except Exception as e:  # une commande ratée ne doit pas couper la session
                print("Erreur commande :", e)
    finally:
        if task:
            task.cancel()
        if sync_task:
            sync_task.cancel()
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
        apps[name] = {k: candidate.get(k, "") for k in ("id", "icon", "kind", "shortcut", "target", "arguments", "appid")}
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
    if not raw:
        raise web.HTTPBadRequest(text="dossier de destination requis")
    dest = pathlib.Path(raw).expanduser()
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
    "web/sw.js", "server/start.bat", "server/start_hidden.vbs", "actualiser le repo.bat",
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
    """Dernière release sans l'API GitHub (limitée à 60 requêtes/heure/IP
    sans compte, vite épuisée) : la page /releases/latest redirige vers
    /releases/tag/vX.Y.Z, et l'archive du tag est téléchargeable en direct.
    """
    import urllib.error
    import urllib.request

    class _NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            return None

    req = urllib.request.Request(
        f"https://github.com/{GITHUB_REPO}/releases/latest",
        headers={"User-Agent": "WiFiMouse/" + VERSION})
    try:
        urllib.request.build_opener(_NoRedirect).open(req, timeout=15)
        return None
    except urllib.error.HTTPError as e:
        location = e.headers.get("Location", "") if e.headers else ""
        match = re.search(r"/releases/tag/(v[0-9][^/]*)$", location)
        if not match:
            if e.code == 404:
                return None
            raise
        tag = match.group(1)
        return {"tag_name": tag, "name": tag, "body": "",
                "html_url": f"https://github.com/{GITHUB_REPO}/releases/tag/{tag}",
                "assets": [{"name": f"WifiMouse-{tag}.zip",
                            "browser_download_url":
                                f"https://codeload.github.com/{GITHUB_REPO}/zip/refs/tags/{tag}"}]}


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


# ---------------- Mise à jour manuelle (actualiser le repo.bat) ----------------
# Rien ne se fait tout seul : la mise à jour ne part que lorsque
# l'utilisateur double-clique actualiser le repo.bat, qui lance
# « server.py --update-now ». On compare alors le dernier commit de main
# sur GitHub à celui installé ; s'il a changé, on télécharge l'archive du
# commit et on l'applique avec sauvegarde. trusted.json et apps.json ne
# sont jamais écrasés.
INSTALLED_COMMIT_FILE = SERVER_DIR / ".installed-commit"


def _github_main_commit():
    """Dernier commit de main via le flux Atom public, sans l'API GitHub
    (limitée à 60 requêtes/heure/IP sans compte)."""
    import urllib.request
    req = urllib.request.Request(
        f"https://github.com/{GITHUB_REPO}/commits/main.atom",
        headers={"User-Agent": "WiFiMouse/" + VERSION})
    with urllib.request.urlopen(req, timeout=15) as resp:
        text = resp.read().decode("utf-8", "replace")
    match = re.search(r"/commit/([0-9a-f]{40})", text)
    if not match:
        raise ValueError("réponse GitHub illisible (sha absent)")
    return match.group(1)


def installed_commit(path=INSTALLED_COMMIT_FILE):
    try:
        sha = pathlib.Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return sha if re.fullmatch(r"[0-9a-f]{40}", sha) else None


def update_now(fetch_commit=_github_main_commit, download=_download,
               apply_zip=apply_update_zip, state_file=INSTALLED_COMMIT_FILE):
    """Mise à jour à la demande (actualiser le repo.bat). Retourne (action, sha) :
    "a-jour" déjà sur le dernier commit ; "mis-a-jour" archive appliquée.
    """
    sha = fetch_commit()
    current = installed_commit(state_file)
    if current == sha:
        return ("a-jour", sha)
    blob = download(f"https://codeload.github.com/{GITHUB_REPO}/zip/{sha}")
    apply_zip(blob)
    pathlib.Path(state_file).write_text(sha + "\n", encoding="utf-8")
    return ("mis-a-jour", sha)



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
    if "--update-now" in sys.argv:
        try:
            action, sha = update_now()
        except Exception as e:
            print(f"Mise à jour impossible : {e}")
            print("Rien n'a été modifié, la version actuelle est conservée.")
            sys.exit(1)
        if action == "a-jour":
            print(f"Déjà à jour (commit {sha[:7]}), rien à faire.")
        else:
            print(f"Mise à jour installée (commit {sha[:7]}).")
        sys.exit(0)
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
