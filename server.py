"""
WiFi Mouse maison - serveur PC
Installation :  pip install aiohttp pynput mss pillow
Lancement    :  python server.py
Puis ouvre sur le téléphone (même WiFi) l'adresse affichée.
Le PIN n'est demandé qu'à la première connexion de chaque appareil.

Fichiers créés à côté du script :
  trusted.json  appareils appairés (supprime-le pour tous les révoquer)
  apps.json     applis du lanceur : {"Nom": "commande"}  (modifie-le librement)

Fonctions : souris/clavier, raccourcis, média, web, lanceur d'applis,
            bureau à distance (mss + pillow), gestionnaire de fichiers.
"""
import asyncio
import io
import json
import os
import pathlib
import random
import secrets
import socket
import string
import subprocess
import sys
import time
import webbrowser

# Doit être fait AVANT pynput/mss : coordonnées écran identiques partout (Windows HiDPI)
if os.name == "nt":
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        pass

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
PIN = f"{secrets.randbelow(1_000_000):06d}"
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
        out.append({"name": name, "icon": v.get("icon", "") if isinstance(v, dict) else ""})
    return out


def app_command(name):
    v = load_apps().get(name)
    return v.get("cmd") if isinstance(v, dict) else v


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
AUTH_STATE = {}


def auth_allowed(ip):
    now = time.monotonic()
    state = AUTH_STATE.get(ip)
    if state is None or now - state["started"] > 60:
        state = {"started": now, "fails": 0, "blocked_until": 0}
        AUTH_STATE[ip] = state
    if now < state["blocked_until"]:
        return False
    return True


def auth_failed(ip):
    now = time.monotonic()
    state = AUTH_STATE.setdefault(ip, {"started": now, "fails": 0, "blocked_until": 0})
    if now - state["started"] > 60:
        state.update(started=now, fails=0, blocked_until=0)
    state["fails"] += 1
    if state["fails"] >= 5:
        state["blocked_until"] = now + 60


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
    elif t == "app":
        cmd = app_command(d.get("name"))  # le téléphone n'envoie qu'un nom, jamais une commande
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
    ok, fails = False, 0
    task, cfg = None, {"s": 0.5, "q": 55}
    client_ip = request.remote or "unknown"
    try:
        async for msg in ws:
            if msg.type != WSMsgType.TEXT:
                continue
            try:
                d = json.loads(msg.data)
            except ValueError:
                continue
            if not ok:
                extra = None
                if not auth_allowed(client_ip):
                    await ws.send_json({"t": "bad", "locked": True})
                    await ws.close()
                    continue
                if d.get("t") == "auth" and d.get("token") in TRUSTED:
                    extra = {}
                elif d.get("t") == "auth" and d.get("pin") == PIN:
                    extra = {"token": trust_new_device()}
                if extra is not None:
                    AUTH_STATE.pop(client_ip, None)
                    ok = True
                    brightness = get_brightness()
                    await ws.send_json({"t": "ok", "apps": apps_list(), "host": socket.gethostname(),
                                        "brightness": brightness,
                                        "features": {"screen": HAVE_SCREEN, "brightness": brightness is not None}, **extra})
                else:
                    fails += 1
                    auth_failed(client_ip)
                    await ws.send_json({"t": "bad"})
                    if fails >= 5:
                        await ws.close()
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


app = web.Application(client_max_size=100 * 1024 * 1024)
app.add_routes([
    web.get("/", index),
    web.get("/ws", ws_handler),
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
    print(f"  PIN     : {PIN}  (6 chiffres, une seule fois par appareil)")
    if not HAVE_BRIGHTNESS:
        print("  Réglage luminosité indisponible : pip install screen-brightness-control")
    if not HAVE_SCREEN:
        print("  Bureau à distance désactivé : pip install mss pillow")
    print("=" * 44)
    web.run_app(app, host="0.0.0.0", port=PORT, print=None)
