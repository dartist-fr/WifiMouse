"""Tests WiFiMouse 0.4.0 — fonctions pures + endpoints (headless, sans pynput).

Lancer :  python -m unittest discover -s tests -v
Aucun test n'applique une vraie mise à jour ni ne touche au vrai PC :
les dossiers temporaires et les contrôleurs factices sont utilisés partout.
"""
import io
import json
import pathlib
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "server"))

import server  # noqa: E402
from aiohttp import FormData  # noqa: E402
from aiohttp.test_utils import TestClient, TestServer  # noqa: E402


class TestPureFunctions(unittest.TestCase):
    def test_version(self):
        self.assertEqual(server.VERSION, "0.4.0")
        self.assertEqual(server.parse_version("v0.4.1"), (0, 4, 1))
        self.assertEqual(server.parse_version("1.2"), (1, 2, 0))
        self.assertEqual(server.parse_version("nimporte"), ())
        self.assertTrue(server.version_newer("v0.5.0"))
        self.assertFalse(server.version_newer("v0.4.0"))
        self.assertFalse(server.version_newer("v0.3.9"))

    def test_format_mac(self):
        self.assertEqual(server.format_mac(0xAABBCCDDEEFF), "AA:BB:CC:DD:EE:FF")
        self.assertIsNone(server.format_mac(0))
        self.assertIsNone(server.format_mac(-1))
        # Bit multicast : MAC aléatoire de uuid.getnode() sans interface réelle
        self.assertIsNone(server.format_mac(0x01BBCCDDEEFF))
        self.assertIsNone(server.format_mac("pas un nombre"))

    def test_server_info(self):
        info = server.server_info()
        self.assertEqual(info["app"], "WiFiMouse")
        self.assertEqual(info["version"], "0.4.0")
        self.assertIn("clipboard", info["features"])
        self.assertEqual(info["wol_available"], bool(info["mac"]))

    def test_presentation_keys(self):
        self.assertEqual(server.presentation_keys("next"), ["pagedown"])
        self.assertEqual(server.presentation_keys("first"), ["ctrl", "home"])
        self.assertEqual(server.presentation_keys("black"), ["b"])
        self.assertEqual(server.presentation_keys("inconnu"), [])

    def test_validate_power(self):
        self.assertEqual(server.validate_power({"a": "lock"}), (True, ""))
        ok, err = server.validate_power({"a": "shutdown"})
        self.assertFalse(ok)
        self.assertIn("confirmation", err)
        self.assertTrue(server.validate_power(
            {"a": "shutdown", "confirm": True}, now=10_000)[0])
        self.assertFalse(server.validate_power({"a": "rm -rf"})[0])
        self.assertFalse(server.validate_power({})[0])
        # Rate-limit : deux arrêts confirmés coup sur coup
        server._power_last["restart"] = 500.0
        self.assertFalse(server.validate_power(
            {"a": "restart", "confirm": True}, now=501.0)[0])
        server._power_last.pop("restart", None)

    def test_clamps_and_url(self):
        self.assertEqual(server.clamp_int(9999, -12, 12), 12)
        self.assertEqual(server.clamp_int("x", 0, 5, 3), 3)
        self.assertTrue(server.valid_http_url("https://example.com/page"))
        self.assertFalse(server.valid_http_url("file:///etc/passwd"))
        self.assertFalse(server.valid_http_url("javascript:alert(1)"))
        self.assertFalse(server.valid_http_url("https://"))

    def test_handle_validation(self):
        server.kb.calls.clear()
        self.assertTrue(server.handle({"t": "text", "s": "bonjour"})["ok"])
        self.assertIn(("type", "bonjour"), server.kb.calls)
        self.assertFalse(server.handle({"t": "click", "b": "inconnu"})["ok"])
        self.assertFalse(server.handle({"t": "hotkey", "keys": ["touche-inexistante"]})["ok"])
        self.assertFalse(server.handle({"t": "url", "u": "file:///etc/passwd"})["ok"])
        self.assertFalse(server.handle({"t": "power", "a": "shutdown"})["ok"])
        self.assertFalse(server.handle({"t": "inconnu"})["ok"])
        self.assertTrue(server.handle({"t": "present", "a": "next"})["ok"])
        self.assertTrue(server.handle({"t": "present", "a": "laser", "x": 2, "y": -1})["ok"])

    def test_clipboard_memory_backend(self):
        backend = server.clipboard_set("texte de test")
        text, backend2 = server.clipboard_get()
        if backend == "memory":  # hors Windows (CI/headless)
            self.assertEqual(text, "texte de test")
            self.assertEqual(backend2, "memory")
        self.assertEqual(server.clipboard_hash("a"), server.clipboard_hash("a"))
        self.assertNotEqual(server.clipboard_hash("a"), server.clipboard_hash("b"))

    def test_sanitize_and_protected(self):
        self.assertEqual(server.sanitize_name("rapport.pdf"), "rapport.pdf")
        self.assertIsNone(server.sanitize_name("../evil"))
        self.assertIsNone(server.sanitize_name("a/b"))
        self.assertIsNone(server.sanitize_name(""))
        self.assertTrue(server.is_protected_path(server.SERVER_DIR / "server.py"))
        self.assertTrue(server.is_protected_path(pathlib.Path.home()))
        self.assertTrue(server.is_protected_path(pathlib.Path("/")))

    def test_select_release_asset(self):
        release = {"assets": [
            {"name": "notes.txt", "browser_download_url": "https://x/notes"},
            {"name": "WiFiMouse-server.zip", "browser_download_url": "https://x/wm.zip"}],
            "zipball_url": "https://x/zipball"}
        self.assertEqual(server.select_release_asset(release)["name"],
                         "WiFiMouse-server.zip")
        self.assertEqual(server.select_release_asset(
            {"assets": [], "zipball_url": "https://x/z"})["browser_download_url"],
            "https://x/z")
        self.assertIsNone(server.select_release_asset({"assets": []}))


class TestUpdateZip(unittest.TestCase):
    def _make_root(self, td):
        root = pathlib.Path(td)
        (root / "server").mkdir()
        (root / "web").mkdir()
        (root / "server" / "server.py").write_text("# ancien\n", encoding="utf-8")
        (root / "web" / "index.html").write_text("ancien", encoding="utf-8")
        (root / "server" / "apps.json").write_text('{"perso": 1}', encoding="utf-8")
        (root / "server" / "trusted.json").write_text('["jeton"]', encoding="utf-8")
        return root

    def _zip(self, members):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as z:
            for name, content in members.items():
                z.writestr(name, content)
        return buf.getvalue()

    def test_apply_preserves_config_and_rollback(self):
        with tempfile.TemporaryDirectory() as td:
            root = self._make_root(td)
            blob = self._zip({
                "WifiMouse-0.5.0/server/server.py": "# nouveau\n",
                "WifiMouse-0.5.0/web/index.html": "nouveau",
                "WifiMouse-0.5.0/server/apps.json": '{"ecrase": 1}',
                "WifiMouse-0.5.0/server/trusted.json": "[]",
                "WifiMouse-0.5.0/../evil.txt": "x",
                "WifiMouse-0.5.0/server/logs/server.log": "x",
            })
            updated, backup = server.apply_update_zip(blob, root)
            self.assertEqual(sorted(updated), ["server/server.py", "web/index.html"])
            self.assertEqual((root / "server" / "server.py").read_text(), "# nouveau\n")
            self.assertEqual((root / "server" / "apps.json").read_text(), '{"perso": 1}')
            self.assertEqual((root / "server" / "trusted.json").read_text(), '["jeton"]')
            self.assertFalse((root.parent / "evil.txt").exists())
            restored = server.restore_backup(backup, root)
            self.assertIn("server/server.py", restored)
            self.assertEqual((root / "server" / "server.py").read_text(), "# ancien\n")

    def test_apply_rejects_bad_archives(self):
        with tempfile.TemporaryDirectory() as td:
            root = self._make_root(td)
            with self.assertRaises(ValueError):
                server.apply_update_zip(b"pas un zip", root)
            with self.assertRaises(ValueError):  # ni server.py ni index.html
                server.apply_update_zip(self._zip({"readme.txt": "x"}), root)
            with self.assertRaises(ValueError):  # syntaxe Python invalide
                server.apply_update_zip(self._zip({"server/server.py": "def (:"}), root)
            self.assertEqual((root / "server" / "server.py").read_text(), "# ancien\n")


class TestEndpoints(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        self._old_trusted_file = server.TRUSTED_FILE
        self._old_apps_file = server.APPS_FILE
        self._old_share_dir = server.share_dir
        server.TRUSTED_FILE = self.root / "trusted.json"
        server.APPS_FILE = self.root / "apps.json"
        server.APPS_FILE.write_text(json.dumps(
            {"Bloc-notes": "notepad",
             "Chrome": {"cmd": "chrome", "icon": "", "favorite": True}}),
            encoding="utf-8")
        share = self.root / "partages"
        share.mkdir()
        server.share_dir = lambda: share
        self.share = share
        self.token = "jeton-de-test"
        server.TRUSTED.add(self.token)
        self.client = TestClient(TestServer(server.make_app()))
        await self.client.start_server()
        self.hdr = {"X-Token": self.token}

    async def asyncTearDown(self):
        await self.client.close()
        server.TRUSTED.discard(self.token)
        server.TRUSTED_FILE = self._old_trusted_file
        server.APPS_FILE = self._old_apps_file
        server.share_dir = self._old_share_dir
        self.tmp.cleanup()

    async def test_info_and_pair(self):
        resp = await self.client.get("/api/info")
        data = await resp.json()
        self.assertEqual(data["version"], "0.4.0")
        resp = await self.client.post("/api/pair", json={})
        data = await resp.json()
        self.assertTrue(data["token"])
        self.assertIn(data["token"], server.TRUSTED)
        server.TRUSTED.discard(data["token"])

    async def test_clipboard_requires_token_and_roundtrip(self):
        resp = await self.client.get("/api/clipboard")
        self.assertEqual(resp.status, 401)
        resp = await self.client.post("/api/clipboard", headers=self.hdr,
                                      json={"text": "copié depuis le téléphone"})
        self.assertEqual(resp.status, 200)
        resp = await self.client.get("/api/clipboard", headers=self.hdr)
        data = await resp.json()
        if data["backend"] == "memory":
            self.assertEqual(data["text"], "copié depuis le téléphone")
        # Anti-doublon
        resp = await self.client.post("/api/clipboard", headers=self.hdr,
                                      json={"text": "copié depuis le téléphone"})
        self.assertTrue((await resp.json()).get("unchanged"))

    async def test_share_text(self):
        resp = await self.client.post("/api/share", headers=self.hdr,
                                      json={"text": "https://example.com",
                                            "action": "save"})
        data = await resp.json()
        self.assertTrue(data["ok"])
        self.assertTrue(pathlib.Path(data["path"]).exists())
        resp = await self.client.post("/api/share", headers=self.hdr,
                                      json={"text": "", "action": "save"})
        self.assertEqual(resp.status, 400)

    async def test_files_ops_and_search(self):
        (self.root / "rapport-final.txt").write_text("contenu", encoding="utf-8")
        sub = self.root / "sous-dossier"
        sub.mkdir()
        (sub / "rapport-brouillon.txt").write_text("x", encoding="utf-8")

        resp = await self.client.get("/api/ls", headers=self.hdr,
                                     params={"path": str(self.root)})
        data = await resp.json()
        self.assertTrue(any(i["name"] == "rapport-final.txt" and i["mtime"]
                            for i in data["items"]))

        resp = await self.client.get("/api/search", headers=self.hdr,
                                     params={"path": str(self.root), "q": "rapport"})
        data = await resp.json()
        self.assertEqual(len(data["items"]), 2)

        resp = await self.client.post("/api/file", headers=self.hdr, json={
            "action": "mkdir", "path": str(self.root), "name": "nouveau"})
        self.assertEqual(resp.status, 200)
        resp = await self.client.post("/api/file", headers=self.hdr, json={
            "action": "rename", "path": str(self.root / "rapport-final.txt"),
            "name": "rapport-v2.txt"})
        self.assertEqual(resp.status, 200)
        self.assertTrue((self.root / "rapport-v2.txt").exists())
        # Suppression sans confirmation : refusée
        resp = await self.client.post("/api/file", headers=self.hdr, json={
            "action": "delete", "path": str(self.root / "rapport-v2.txt")})
        self.assertEqual(resp.status, 400)
        resp = await self.client.post("/api/file", headers=self.hdr, json={
            "action": "delete", "path": str(self.root / "rapport-v2.txt"),
            "confirm": True})
        self.assertEqual(resp.status, 200)
        # Chemin protégé
        resp = await self.client.post("/api/file", headers=self.hdr, json={
            "action": "delete", "path": str(pathlib.Path.home()), "confirm": True})
        self.assertEqual(resp.status, 403)

    async def test_upload_to_share_dir(self):
        form = FormData()
        form.add_field("file", b"photo fictive", filename="photo.jpg",
                       content_type="image/jpeg")
        resp = await self.client.post("/api/up", headers=self.hdr, data=form)
        data = await resp.json()
        self.assertEqual(data["saved"], ["photo.jpg"])
        self.assertTrue((self.share / "photo.jpg").exists())
        self.assertEqual(data["paths"], [str(self.share / "photo.jpg")])

    async def test_apps_favorite_sort_and_toggle(self):
        resp = await self.client.get("/api/apps", headers=self.hdr)
        data = await resp.json()
        self.assertEqual(data["apps"][0]["name"], "Chrome")  # favori d'abord
        resp = await self.client.post("/api/apps", headers=self.hdr, json={
            "action": "toggle_favorite", "name": "Bloc-notes"})
        data = await resp.json()
        bloc = next(a for a in data["apps"] if a["name"] == "Bloc-notes")
        self.assertTrue(bloc["favorite"])

    async def test_update_check_requires_token(self):
        resp = await self.client.get("/api/update/check")
        self.assertEqual(resp.status, 401)
        resp = await self.client.post("/api/update/apply", headers=self.hdr,
                                      json={})
        self.assertEqual(resp.status, 400)  # confirmation requise

    async def test_websocket_auth_present_and_power_guard(self):
        server.kb.calls.clear()
        async with self.client.ws_connect("/ws") as ws:
            await ws.send_json({"t": "auth", "token": self.token})
            msg = await ws.receive_json()
            self.assertEqual(msg["t"], "ok")
            self.assertEqual(msg["version"], "0.4.0")
            self.assertIn("presentation", msg["features"])
            await ws.send_json({"t": "present", "a": "next"})
            await ws.send_json({"t": "power", "a": "shutdown"})  # sans confirmation
            msg = await ws.receive_json()
            self.assertEqual(msg["t"], "result")
            self.assertFalse(msg["ok"])
            self.assertIn("confirmation", msg["error"])


if __name__ == "__main__":
    unittest.main()


class TestManualUpdate(unittest.TestCase):
    SHA_A = "a" * 40
    SHA_B = "b" * 40

    def test_first_run_applies_latest_commit(self):
        with tempfile.TemporaryDirectory() as td:
            state = pathlib.Path(td) / ".installed-commit"
            applied = []
            action, sha = server.update_now(
                fetch_commit=lambda: self.SHA_A,
                download=lambda url: b"zip",
                apply_zip=lambda blob: applied.append(blob),
                state_file=state)
            self.assertEqual((action, sha), ("mis-a-jour", self.SHA_A))
            self.assertEqual(applied, [b"zip"])
            self.assertEqual(server.installed_commit(state), self.SHA_A)

    def test_up_to_date_does_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            state = pathlib.Path(td) / ".installed-commit"
            state.write_text(self.SHA_A + "\n", encoding="utf-8")
            action, _ = server.update_now(
                fetch_commit=lambda: self.SHA_A,
                download=lambda url: self.fail("téléchargement inattendu"),
                apply_zip=lambda blob: self.fail("application inattendue"),
                state_file=state)
            self.assertEqual(action, "a-jour")

    def test_new_commit_downloads_applies_and_records(self):
        with tempfile.TemporaryDirectory() as td:
            state = pathlib.Path(td) / ".installed-commit"
            state.write_text(self.SHA_A + "\n", encoding="utf-8")
            seen = {}
            def fake_download(url):
                seen["url"] = url
                return b"zip"
            def fake_apply(blob):
                seen["blob"] = blob
                return (["server/server.py"], pathlib.Path(td))
            action, sha = server.update_now(
                fetch_commit=lambda: self.SHA_B,
                download=fake_download, apply_zip=fake_apply, state_file=state)
            self.assertEqual((action, sha), ("mis-a-jour", self.SHA_B))
            self.assertTrue(seen["url"].endswith("/zip/" + self.SHA_B))
            self.assertEqual(seen["blob"], b"zip")
            self.assertEqual(server.installed_commit(state), self.SHA_B)

    def test_failed_apply_keeps_old_commit(self):
        with tempfile.TemporaryDirectory() as td:
            state = pathlib.Path(td) / ".installed-commit"
            state.write_text(self.SHA_A + "\n", encoding="utf-8")
            def bad_apply(blob):
                raise ValueError("archive refusée")
            with self.assertRaises(ValueError):
                server.update_now(
                    fetch_commit=lambda: self.SHA_B,
                    download=lambda url: b"zip", apply_zip=bad_apply,
                    state_file=state)
            self.assertEqual(server.installed_commit(state), self.SHA_A)


class TestClipboardOpenRetry(unittest.TestCase):
    def test_retries_until_clipboard_free(self):
        calls = {"n": 0}
        class FakeUser32:
            def OpenClipboard(self, _):
                calls["n"] += 1
                return calls["n"] >= 3
        self.assertTrue(server._open_clipboard(FakeUser32(), attempts=5, delay=0, sleep=lambda s: None))
        self.assertEqual(calls["n"], 3)

    def test_gives_up_after_attempts(self):
        class FakeUser32:
            def OpenClipboard(self, _):
                return False
        self.assertFalse(server._open_clipboard(FakeUser32(), attempts=3, delay=0, sleep=lambda s: None))
