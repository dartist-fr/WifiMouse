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
import secrets
import socket
import string
import subprocess
import sys
import threading
import time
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
from pynput.keyboard import Controller as Keyboard, Key
from pynput.mouse import Button, Controller as Mouse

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
except ImportError:
    HAVE_SCREEN = False

PORT = 8765
DISCOVERY_PORT = 8766  # UDP : l'appli téléphone cherche les PC WiFiMouse ici
ROOT = pathlib.Path(__file__).parent
TRUSTED_FILE = ROOT / "trusted.json"
APPS_FILE = ROOT / "apps.json"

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
                        "id": v.get("id", name)})
        else:
            out.append({"name": name, "icon": "", "kind": "command", "id": name})
    return out


def discover_apps():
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
    "home": Key.home, "end": Key.end, "pageup": Key.page_up,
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
        with mss.mss() as sct:
            _monitor = dict(sct.monitors[1])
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


def handle(d):
    t = d.get("t")
    if t == "move":
        mouse.move(int(d.get("dx", 0)), int(d.get("dy", 0)))
    elif t == "abs" and HAVE_SCREEN:
        move_abs(d.get("x", 0), d.get("y", 0))
    elif t == "click":
        mouse.click(BUTTONS.get(d.get("b"), Button.left), int(d.get("n", 1)))
    elif t == "down":
        mouse.press(BUTTONS.get(d.get("b"), Button.left))
    elif t == "up":
        mouse.release(BUTTONS.get(d.get("b"), Button.left))
    elif t == "scroll":
        mouse.scroll(0, max(-12, min(12, int(d.get("dy", 0)))))
    elif t == "text":
        kb.type(str(d.get("s", "")))
    elif t == "hotkey":
        hotkey(d.get("keys", []))
    elif t == "volume":
        direction = int(d.get("direction", 0))
        if os.name == "nt" and direction in (-1, 1):
            # Utilise directement les touches multimédia Windows :
            # VK_VOLUME_DOWN (0xAE) / VK_VOLUME_UP (0xAF).
            import ctypes
            vk = 0xAF if direction > 0 else 0xAE
            ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
            ctypes.windll.user32.keybd_event(vk, 0, 2, 0)
        elif direction in (-1, 1):
            hotkey(["volup" if direction > 0 else "voldown"])
    elif t == "app":
        name = str(d.get("name", ""))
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
    elif t == "bs":
        for _ in range(min(int(d.get("n", 1)), 50)):
            kb.press(Key.backspace)
            kb.release(Key.backspace)
    elif t == "power" and os.name == "nt":
        cmd = POWER.get(d.get("a"))
        if cmd:
            subprocess.Popen(cmd, shell=True)
    elif t == "url":
        u = str(d.get("u", ""))
        if u.startswith(("http://", "https://")):
            webbrowser.open(u)


# ---------------- Bureau à distance ----------------

def grab_jpeg(scale, quality):
    with mss.mss() as sct:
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
        await asyncio.sleep(max(0.0, 0.1 - (loop.time() - t0)))


# ---------------- WebSocket ----------------

async def ws_handler(request):
    ws = web.WebSocketResponse(heartbeat=20, max_msg_size=1 << 20)
    await ws.prepare(request)
    ok = False
    task, cfg = None, {"s": 0.5, "q": 55}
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
                    await ws.send_json({"t": "ok", "apps": apps_list(), "host": socket.gethostname(),
                                        "brightness": brightness,
                                        # Afficher le réglage dès que le module est disponible.
                                        # La lecture initiale peut échouer sur certains écrans Windows,
                                        # sans que cela signifie que l'écriture est impossible.
                                        "features": {"screen": HAVE_SCREEN, "brightness": HAVE_BRIGHTNESS}, **extra})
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
                    cfg["q"] = min(90, max(20, int(d.get("q", 55))))
                    if task is None or task.done():
                        task = asyncio.create_task(stream_screen(ws, cfg))
                elif task:
                    task.cancel()
                    task = None
                continue
            try:
                handle(d)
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
        return web.json_response({"apps": apps_list(), "available": discover_apps()})
    data = await request.json()
    apps = load_apps()
    action = data.get("action")
    if action == "add":
        candidate_id = str(data.get("id", ""))
        candidate = next((a for a in discover_apps() if a["id"] == candidate_id), None)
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
            items = [{"name": d, "path": d, "dir": True, "size": 0} for d in drives()]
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
                size = 0 if isd else e.stat().st_size
            except OSError:
                continue
            items.append({"name": e.name, "path": str(pathlib.Path(e.path)), "dir": isd, "size": size})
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


async def api_up(request):
    check(request)
    dest = pathlib.Path(request.query.get("path", "")).expanduser()
    if not dest.is_dir():
        raise web.HTTPBadRequest()
    saved = []
    reader = await request.multipart()
    async for part in reader:
        if not part.filename:
            continue
        target = unique(dest / pathlib.Path(part.filename).name)
        with open(target, "wb") as f:
            while True:
                chunk = await part.read_chunk()
                if not chunk:
                    break
                f.write(chunk)
        saved.append(target.name)
    return web.json_response({"saved": saved})


async def api_open(request):
    check(request)
    d = await request.json()
    p = pathlib.Path(str(d.get("path", "")))
    if not p.exists():
        raise web.HTTPNotFound()
    if os.name == "nt":
        os.startfile(p)
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(p)])
    else:
        subprocess.Popen(["xdg-open", str(p)])
    return web.json_response({"ok": True})


STATIC = {
    "/manifest.webmanifest": ("manifest.webmanifest", "application/manifest+json"),
    "/sw.js": ("sw.js", "application/javascript"),
    "/icon-192.png": ("icon-192.png", "image/png"),
    "/icon-512.png": ("icon-512.png", "image/png"),
    "/icon-maskable.png": ("icon-maskable.png", "image/png"),
}


def static_handler(fname, ctype):
    async def handler(request):
        p = ROOT / fname
        if not p.is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(p, headers={"Content-Type": ctype, "Cache-Control": "no-cache"})
    return handler


async def index(request):
    return web.FileResponse(ROOT / "index.html", headers={"Cache-Control": "no-cache"})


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
    return json.dumps({"app": "WiFiMouse", "name": socket.gethostname(),
                       "port": PORT, "version": 1}).encode()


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
    return web.json_response({"app": "WiFiMouse", "name": socket.gethostname(),
                              "port": PORT, "version": 1})


app = web.Application(client_max_size=100 * 1024 * 1024)
app.add_routes([
    web.get("/", index),
    web.get("/ws", ws_handler),
    web.get("/api/info", api_info),
    web.get("/api/apps", api_apps),
    web.post("/api/apps", api_apps),
    web.get("/api/ls", api_ls),
    web.get("/api/dl", api_dl),
    web.post("/api/up", api_up),
    web.post("/api/open", api_open),
    *[web.get(path, static_handler(f, c)) for path, (f, c) in STATIC.items()],
])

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
