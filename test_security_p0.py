import dataclasses
import http.client
import io
import json
import os
import sys
import tempfile
import threading
import types
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

# Test-only Python 3.9 compatibility shim so production Python 3.10+ code stays untouched
_orig_dataclass = dataclasses.dataclass


def _compat_dataclass(*args, **kwargs):
    kwargs.pop("slots", None)
    return _orig_dataclass(*args, **kwargs)


dataclasses.dataclass = _compat_dataclass

if "itsdangerous" not in sys.modules:
    _its = types.ModuleType("itsdangerous")

    class _BadSignature(Exception):
        pass

    class _URLSafeSerializer:
        def __init__(self, secret_key, salt="itsdangerous"):
            self.secret_key = secret_key

        def dumps(self, obj):
            return json.dumps(obj)

        def loads(self, s):
            return json.loads(s)

    _its.BadSignature = _BadSignature
    _its.URLSafeSerializer = _URLSafeSerializer
    sys.modules["itsdangerous"] = _its

if "bcrypt" not in sys.modules:
    _bc = types.ModuleType("bcrypt")
    _bc.gensalt = lambda rounds=12: b"$2b$12$stub"
    _bc.hashpw = lambda pw, salt: b"$2b$12$stubhash"
    _bc.checkpw = lambda pw, hashed: True
    sys.modules["bcrypt"] = _bc

if "psycopg" not in sys.modules:
    _pg = types.ModuleType("psycopg")
    _pg_rows = types.ModuleType("psycopg.rows")
    _pg_rows.dict_row = object()
    _pg.Connection = object
    _pg.rows = _pg_rows
    _pg.connect = lambda *a, **kw: None
    sys.modules["psycopg"] = _pg
    sys.modules["psycopg.rows"] = _pg_rows

from pet_image_tool.models import AppConfig
from pet_image_tool import scene_access, web_app


def _make_test_config(root: Path) -> AppConfig:
    model_dir = root / "models"
    scene_dir = root / "scenes"
    output_dir = root / "outputs"
    log_dir = root / "logs"
    for d in (model_dir, scene_dir, output_dir, log_dir):
        d.mkdir(parents=True, exist_ok=True)
    return AppConfig(
        general_rules_path=root / "general.md",
        pipeline_rules_path=root / "pipeline.md",
        product_data_path=root / "products",
        model_library_path=model_dir,
        scene_library_path=scene_dir,
        output_root=output_dir,
        log_root=log_dir,
        workflow_template_path=root / "workflow.json",
    )


class DummyService:
    pass


def _make_state(root: Path) -> web_app.WebAppState:
    cfg = _make_test_config(root)
    return web_app.WebAppState(
        config=cfg,
        service=DummyService(),
        platform_store=None,
    )


class AiImageSecurityP0Tests(unittest.TestCase):
    def test_kb005_scene_and_directory_traversal_blocked_for_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = _make_state(root)
            owner_a = {"id": 11, "username": "shop_a", "role": "owner", "status": "active"}
            owner_b = {"id": 12, "username": "shop_b", "role": "owner", "status": "active"}

            # Create private scene image for owner B and product upload for owner B and prepared input
            scene_b_dir = state.config.scene_library_path / "B私有场景"
            scene_b_dir.mkdir(parents=True)
            scene_b_img = scene_b_dir / "background.png"
            scene_b_img.write_bytes(b"PNGDATA_B")
            scene_access.assign_scene_access(
                state.config.scene_library_path,
                "B私有场景",
                scope="exclusive",
                owner_user_id=12,
                owner_username="shop_b",
                assignment_source="admin",
            )

            upload_b = web_app._account_product_upload_root(state.config, owner_b) / "p1"
            upload_b.mkdir(parents=True)
            upload_b_img = upload_b / "front.png"
            upload_b_img.write_bytes(b"PROD_B")

            prepared_img = state.config.log_root.parent / "web_prepared_inputs" / "t1" / "prep.png"
            prepared_img.parent.mkdir(parents=True)
            prepared_img.write_bytes(b"PREP")

            handler_cls = web_app._make_handler(state)
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                with patch.object(handler_cls, "_current_user", return_value=owner_a), \
                     patch.object(handler_cls, "_account_mode_enabled", return_value=True), \
                     patch.object(handler_cls, "_account_mode_required", return_value=True):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)

                    # 1. /api/list-directories -> 403
                    conn.request("POST", "/api/list-directories", body="{}", headers={"Content-Type": "application/json"})
                    r1 = conn.getresponse()
                    r1.read()
                    self.assertEqual(r1.status, 403)

                    # 2. /api/product-root -> 403
                    conn.request("POST", "/api/product-root", body=json.dumps({"productRoot": str(scene_b_dir)}), headers={"Content-Type": "application/json"})
                    r2 = conn.getresponse()
                    r2.read()
                    self.assertEqual(r2.status, 403)

                    # 3. /media?asset=product even with poisoned product_root pointing to scene_library_path -> 403
                    from urllib.parse import quote
                    with patch.object(web_app, "_effective_account_web_ui_preferences", return_value={"product_root": str(state.config.scene_library_path)}):
                        conn.request("GET", f"/media?asset=product&product={quote('B私有场景')}&image=0")
                        r3 = conn.getresponse()
                        r3.read()
                        self.assertEqual(r3.status, 403)

                    # 4. /media?path=... pointing to owner B's private scene -> 403
                    conn.request("GET", f"/media?path={quote(str(scene_b_img))}")
                    r4 = conn.getresponse()
                    r4.read()
                    self.assertEqual(r4.status, 403)

                    # 5. /media?path=... pointing to owner B's product upload -> 403
                    conn.request("GET", f"/media?path={quote(str(upload_b_img))}")
                    r5 = conn.getresponse()
                    r5.read()
                    self.assertEqual(r5.status, 403)

                    # 6. /media?path=... pointing to web_prepared_inputs -> 403
                    conn.request("GET", f"/media?path={quote(str(prepared_img))}")
                    r6 = conn.getresponse()
                    r6.read()
                    self.assertEqual(r6.status, 403)

                    # 7. /api/scan pointing to owner B upload -> 403
                    conn.request("GET", f"/api/scan?root={quote(str(upload_b))}")
                    r7 = conn.getresponse()
                    r7.read()
                    self.assertEqual(r7.status, 403)
                    conn.close()
            finally:
                server.shutdown()
                server.server_close()

    def test_parse_form_data_prevents_traversal_and_fd_leak(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            upload_root = root / "logs" / "web_uploads"
            evil_dir = root / "logs" / "imagegen_tasks"
            evil_dir.mkdir(parents=True, exist_ok=True)
            upload_root.mkdir(parents=True, exist_ok=True)

            boundary = "----TestBoundary123"
            body = (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="../imagegen_tasks/evil"; filename="pic.png"\r\n'
                f"Content-Type: image/png\r\n\r\n"
                f"PNGDATA\r\n"
                f"--{boundary}--\r\n"
            ).encode("utf-8")
            headers = {"content-type": f"multipart/form-data; boundary={boundary}"}

            before_fds = len(os.listdir("/dev/fd"))
            for _ in range(30):
                _fields, files = web_app.parse_form_data(headers, body, upload_root)
                target = files["../imagegen_tasks/evil"]
                self.assertEqual(target.parent.resolve(), upload_root.resolve())
                self.assertEqual(list(evil_dir.iterdir()), [])
                target.unlink()
            after_fds = len(os.listdir("/dev/fd"))
            self.assertLessEqual(after_fds - before_fds, 2)

    def test_ark_imagegen_run_canonicalizes_path_and_blocks_unrecorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = _make_state(root)
            owner_a = {"id": 11, "username": "shop_a", "role": "owner", "status": "active"}

            task_dir = web_app._imagegen_task_dir(state.config)
            task_dir.mkdir(parents=True, exist_ok=True)
            pkg = state.config.log_root / "task_a.jsonl"
            pkg.write_text('{"job_id": "j1"}\n', encoding="utf-8")
            (task_dir / "t_a.json").write_text(
                json.dumps({"task_id": "t_a", "user_id": 11, "package_path": str(pkg)}),
                encoding="utf-8",
            )
            unrecorded_pkg = state.config.log_root / "unrecorded.jsonl"
            unrecorded_pkg.write_text('{"job_id": "j2"}\n', encoding="utf-8")

            non_canonical = str(state.config.log_root / "sub" / ".." / "task_a.jsonl")
            (state.config.log_root / "sub").mkdir(exist_ok=True)

            handler_cls = web_app._make_handler(state)
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                with patch.object(handler_cls, "_current_user", return_value=owner_a), \
                     patch.object(handler_cls, "_account_mode_enabled", return_value=True):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    # 1. Non-canonical path to existing task hits 410 DIRECT_RETRY_DISABLED
                    conn.request(
                        "POST",
                        "/api/ark-imagegen-run",
                        body=json.dumps({"packagePath": non_canonical}),
                        headers={"Content-Type": "application/json"},
                    )
                    r1 = conn.getresponse()
                    b1 = json.loads(r1.read().decode("utf-8"))
                    self.assertEqual(r1.status, 410)
                    self.assertEqual(b1.get("code"), "DIRECT_RETRY_DISABLED")

                    # 2. Unrecorded log_root path hits 403 IMAGEGEN_TASK_FORBIDDEN for non-admin
                    conn.request(
                        "POST",
                        "/api/ark-imagegen-run",
                        body=json.dumps({"packagePath": str(unrecorded_pkg)}),
                        headers={"Content-Type": "application/json"},
                    )
                    r2 = conn.getresponse()
                    b2 = json.loads(r2.read().decode("utf-8"))
                    self.assertEqual(r2.status, 403)
                    self.assertEqual(b2.get("error"), "IMAGEGEN_TASK_FORBIDDEN")
                    conn.close()
            finally:
                server.shutdown()
                server.server_close()

    def test_openai_key_not_exfiltrated_via_new_base_url_and_ark_ssrf_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = _make_state(root)
            owner_a = {"id": 11, "username": "shop_a", "role": "owner", "status": "active"}
            admin = {"id": 1, "username": "admin", "role": "admin", "status": "active"}

            handler_cls = web_app._make_handler(state)
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                # 1. Empty apiKey + changed baseUrl must reject with 400 and NEVER call validate_openai_api_key
                with patch.object(handler_cls, "_current_user", return_value=owner_a), \
                     patch.object(web_app, "_account_image_key_row", return_value={"api_key": "sk-secret", "base_url": "https://api.openai.com/v1"}), \
                     patch.object(web_app, "validate_openai_api_key", side_effect=AssertionError("must not call remote validator")):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    conn.request(
                        "POST",
                        "/api/image-provider-key",
                        body=json.dumps({"provider": "openai", "apiKey": "", "baseUrl": "https://attacker.example.com/v1"}),
                        headers={"Content-Type": "application/json"},
                    )
                    resp = conn.getresponse()
                    resp.read()
                    self.assertEqual(resp.status, 400)
                    conn.close()

                # 2. _validate_ark_api_key rejects http / loopback / metadata / non-Ark domains without calling _provider_urlopen
                with patch.object(web_app, "_provider_urlopen", side_effect=AssertionError("must not open network")):
                    for bad_url in (
                        "http://ark.cn-beijing.volces.com/api/v3/images/generations",
                        "https://127.0.0.1/api/v3/images/generations",
                        "https://169.254.169.254/latest/meta-data",
                        "https://evil.example.com/api/v3/images/generations",
                    ):
                        res = web_app._validate_ark_api_key("ark-secret-1234567890", bad_url)
                        self.assertFalse(res["ok"], bad_url)
                        self.assertEqual(res["status"], "invalid_endpoint", bad_url)

                # 3. _save_ark_key does NOT write .env.local when validation fails
                env_file = root / ".env.local"
                with patch.object(handler_cls, "_current_user", return_value=admin), \
                     patch.object(handler_cls, "_account_mode_enabled", return_value=True), \
                     patch.object(web_app, "_ark_env_path", return_value=env_file):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    conn.request(
                        "POST",
                        "/api/ark-key",
                        body=json.dumps({"apiKey": "ark-secret-1234567890", "endpoint": "https://evil.example.com/v3/images/generations"}),
                        headers={"Content-Type": "application/json"},
                    )
                    resp = conn.getresponse()
                    resp.read()
                    self.assertEqual(resp.status, 400)
                    self.assertFalse(env_file.exists())
                    conn.close()
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
