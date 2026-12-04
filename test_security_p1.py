import base64
import hashlib
import hmac
import http.client
import json
import os
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import patch

import test_security_p0  # installs test-only Python 3.9 compat shims
from pet_image_tool import scene_access, web_app


class AiImageSecurityP1Tests(unittest.TestCase):
    def test_save_web_ui_preferences_preserves_users_and_local_prices(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = test_security_p0._make_test_config(root)
            prefs_path = web_app._web_ui_preferences_path(cfg)
            initial = {
                "product_root": str(root / "old"),
                "users": {
                    "11": {"image_provider": "openai", "image_model": "gpt-image-1"},
                    "12": {"image_provider": "ark", "image_model": "doubao-seedream-5-5-261028"},
                },
                "local_price_cents_by_admin": {"1": 150},
            }
            prefs_path.parent.mkdir(parents=True, exist_ok=True)
            prefs_path.write_text(json.dumps(initial), encoding="utf-8")

            web_app._save_web_ui_preferences(cfg, {"product_root": str(root / "new")})
            after = web_app._load_all_web_ui_preferences(cfg)
            self.assertEqual(after["product_root"], str(root / "new"))
            self.assertEqual(after["users"], initial["users"])
            self.assertEqual(after["local_price_cents_by_admin"], initial["local_price_cents_by_admin"])

    def test_post_audit_requires_admin(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = test_security_p0._make_state(root)
            owner = {"id": 11, "username": "shop_a", "role": "owner", "status": "active"}

            handler_cls = web_app._make_handler(state)
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            try:
                with patch.object(handler_cls, "_current_user", return_value=owner), \
                     patch.object(handler_cls, "_account_mode_enabled", return_value=True):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    conn.request("POST", "/api/audit", body="{}", headers={"Content-Type": "application/json"})
                    resp = conn.getresponse()
                    resp.read()
                    self.assertEqual(resp.status, 403)
                    conn.close()
            finally:
                server.shutdown()
                server.server_close()

    def test_scene_access_fail_closed_on_corrupted_registry_and_missing_scope(self):
        with tempfile.TemporaryDirectory() as tmp:
            scene_root = Path(tmp) / "scenes"
            scene_root.mkdir(parents=True)
            reg_path = scene_root / scene_access.REGISTRY_FILENAME
            reg_path.write_text("{corrupted-json", encoding="utf-8")

            with self.assertRaises(RuntimeError):
                scene_access.sync_scene_registry(scene_root, [{"id": "s1", "name": "s1"}], [])
            # Corrupted file must NOT be overwritten
            self.assertEqual(reg_path.read_text(encoding="utf-8"), "{corrupted-json")

            owner = {"id": 11, "username": "shop_a", "role": "owner"}
            self.assertFalse(scene_access.can_view_scene({}, owner))
            self.assertFalse(scene_access.can_view_scene({"scope": "unknown"}, owner))
            self.assertTrue(scene_access.can_view_scene({"scope": "shared"}, owner))

    def test_review_approved_download_zip_path_is_unique_same_second(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = test_security_p0._make_state(root)
            img = root / "out.png"
            img.write_bytes(b"PNG")
            review = {
                "items": [
                    {"job_id": "j1", "output_path": str(img), "product_name": "P1", "model_breed": "M1", "scene_id": "S1"},
                ]
            }
            with patch.object(web_app.time, "time", return_value=1700000000.0):
                z1 = web_app._review_approved_download_zip_path(state, review, ["j1"])
                z2 = web_app._review_approved_download_zip_path(state, review, ["j1"])
            self.assertNotEqual(z1, z2)
            self.assertTrue(z1.exists() and z2.exists())

    def test_p2_pbkdf2_operator_login_and_disabled_user_not_reactivated(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            acc_path = root / "operator_accounts.json"
            salt = "0123456789abcdef0123456789abcdef"
            derived = hashlib.pbkdf2_hmac("sha256", b"StrongPass!9", salt.encode("utf-8"), 310000, dklen=32)
            digest = f"pbkdf2_sha256$310000${base64.b64encode(derived).decode('ascii')}"
            acc_path.write_text(
                json.dumps({
                    "accounts": [{
                        "username": "shop_pbkdf2",
                        "owner": "shop_pbkdf2",
                        "role": "owner",
                        "enabled": True,
                        "password_salt": salt,
                        "password_hash": digest,
                        "modules": ["ai"],
                    }]
                }),
                encoding="utf-8",
            )
            with patch.object(web_app, "_operator_accounts_path", return_value=acc_path):
                seen_ok, acct_ok = web_app._operator_account_login_result("shop_pbkdf2", "StrongPass!9")
                seen_bad, acct_bad = web_app._operator_account_login_result("shop_pbkdf2", "WrongPass")
            self.assertTrue(seen_ok and acct_ok is not None and acct_ok["username"] == "shop_pbkdf2")
            self.assertTrue(seen_bad and acct_bad is None)

            store = {
                "next_user_id": 2,
                "users": {
                    "shop_disabled": {
                        "id": 9,
                        "username": "shop_disabled",
                        "password_hash": "x",
                        "role": "user",
                        "status": "disabled",
                    }
                },
                "balances": {9: 0},
            }
            ensured = web_app._ensure_local_operator_user(store, {"username": "shop_disabled", "role": "user"})
            self.assertEqual(ensured["status"], "disabled")

    def test_p2_handoff_one_time_nonce_and_headers_and_disabled_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = test_security_p0._make_state(root)
            secret = "handoff-secret-xyz"
            payload_obj = {
                "username": "shop_h1",
                "role": "owner",
                "modules": ["ai"],
                "exp": int(time.time()) + 120,
                "nonce": "nonce-unique-1",
            }
            encoded = base64.urlsafe_b64encode(json.dumps(payload_obj).encode("utf-8")).decode("ascii").rstrip("=")
            sig = hmac.new(secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).hexdigest()
            token = f"{encoded}.{sig}"

            handler_cls = web_app._make_handler(state)
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            fake_store = {
                "next_user_id": 2,
                "users": {},
                "balances": {},
                "sessions": {},
            }
            try:
                with patch.dict(os.environ, {"PETCIRCLE_AI_HANDOFF_SECRET": secret}, clear=False), \
                     patch.object(web_app, "_operator_account_for_username", return_value={"username": "shop_h1", "role": "owner", "modules": ["ai"], "enabled": True}), \
                     patch.object(web_app, "_platform_store", return_value=fake_store), \
                     patch.object(handler_cls, "_create_session_for_user", return_value="sess-1"):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    conn.request("GET", f"/?workbench_token={token}")
                    r1 = conn.getresponse()
                    r1.read()
                    self.assertEqual(r1.status, 302)
                    self.assertEqual(r1.getheader("Cache-Control"), "no-store")
                    self.assertEqual(r1.getheader("Referrer-Policy"), "no-referrer")

                    # Replay of same nonce must fail with 401
                    conn.request("GET", f"/?workbench_token={token}")
                    r2 = conn.getresponse()
                    r2.read()
                    self.assertEqual(r2.status, 401)
                    conn.close()
            finally:
                server.shutdown()
                server.server_close()

    def test_p2_cross_midnight_duplicate_and_batch_limit_and_review_regen_dedup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = test_security_p0._make_state(root)
            task_dir = web_app._imagegen_task_dir(state.config)
            task_dir.mkdir(parents=True, exist_ok=True)
            yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y%m%d")
            prev_pkg = task_dir / f"{yesterday}_235800_prev.jsonl"
            job_row = {
                "job_id": "job1",
                "product_name": "ProdA",
                "model_breed": "Corgi",
                "scene_id": "scene1",
                "view": "front",
                "provider_billing": True,
            }
            prev_pkg.write_text(json.dumps(job_row) + "\n", encoding="utf-8")
            prev_rec = {
                "task_id": f"{yesterday}_235800_prev",
                "engine": "ark",
                "provider": "ark",
                "generation_model": "doubao-seedream-5-5-261028",
                "created_at": (datetime.now() - timedelta(minutes=5)).isoformat(),
                "background_started_at": datetime.now().isoformat(),
                "package_path": str(prev_pkg),
                "billing_user_id": 1,
                "status": {"total_jobs": 1, "completed_outputs": 1},
            }
            (task_dir / f"{yesterday}_235800_prev.json").write_text(json.dumps(prev_rec), encoding="utf-8")

            cur_pkg = task_dir / "today_pending.jsonl"
            cur_pkg.write_text(json.dumps(job_row) + "\n", encoding="utf-8")
            dup = web_app._recent_duplicate_generation(state, cur_pkg, 1, provider="ark", generation_model="doubao-seedream-5-5-261028")
            self.assertIsNotNone(dup)
            self.assertEqual(dup["task_id"], f"{yesterday}_235800_prev")

            # Batch size limit on _export_imagegen_batch and _export_review_regeneration_imagegen
            prod_root = root / "products"
            (prod_root / "ProdA").mkdir(parents=True)
            handler_cls = web_app._make_handler(state)
            server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
            port = server.server_address[1]
            t = threading.Thread(target=server.serve_forever, daemon=True)
            t.start()
            admin = {"id": 1, "username": "admin1", "role": "admin", "status": "active"}
            try:
                def fake_export_pkg(cfg, *, output_path, **_kw):
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    output_path.write_text(json.dumps(job_row) + "\n" + json.dumps({**job_row, "job_id": "job2"}) + "\n", encoding="utf-8")
                    return output_path

                def fake_regen_pkg(cfg, *, output_path, **_kw):
                    output_path.parent.mkdir(parents=True, exist_ok=True)
                    output_path.write_text(json.dumps(job_row) + "\n" + json.dumps({**job_row, "job_id": "job2"}) + "\n", encoding="utf-8")
                    return output_path

                with patch.dict(os.environ, {"PET_IMAGE_MAX_PER_BATCH": "1"}, clear=False), \
                     patch.object(handler_cls, "_current_user", return_value=admin), \
                     patch.object(handler_cls, "_account_mode_enabled", return_value=True), \
                     patch.object(handler_cls, "_current_user_can_view_scene", return_value=True), \
                     patch.object(handler_cls, "_generation_connection", return_value={"base_url": "https://ark.cn-beijing.volces.com/api/v3", "api_key": "k", "endpoint": "ep"}), \
                     patch.object(handler_cls, "_generation_model", return_value="doubao-seedream-5-5-261028"), \
                     patch.object(handler_cls, "_precheck_generation_billing", return_value=None), \
                     patch.object(web_app, "prepare_web_batch_root", return_value=prod_root), \
                     patch.object(state.service, "export_imagegen_batch_job_package", side_effect=fake_export_pkg, create=True), \
                     patch.object(state.service, "export_review_regeneration_imagegen_package", side_effect=fake_regen_pkg, create=True), \
                     patch.object(handler_cls, "_review_response_payload", return_value={"items": [{"job_id": "job1"}], "summary": {}}):
                    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
                    conn.request("POST", "/api/export-imagegen-batch", body=json.dumps({"productRoot": str(prod_root), "scenes": ["scene1"]}), headers={"Content-Type": "application/json"})
                    rb = conn.getresponse()
                    rb_body = json.loads(rb.read())
                    self.assertEqual(rb.status, 400)
                    self.assertEqual(rb_body["code"], "BATCH_LIMIT_EXCEEDED")

                    conn.request("POST", "/api/review-regenerate-imagegen", body=json.dumps({}), headers={"Content-Type": "application/json"})
                    rr = conn.getresponse()
                    rr_body = json.loads(rr.read())
                    self.assertEqual(rr.status, 400)
                    self.assertEqual(rr_body["code"], "BATCH_LIMIT_EXCEEDED")

                with patch.dict(os.environ, {"PET_IMAGE_MAX_PER_BATCH": "10"}, clear=False), \
                     patch.object(handler_cls, "_current_user", return_value=admin), \
                     patch.object(handler_cls, "_account_mode_enabled", return_value=True), \
                     patch.object(handler_cls, "_generation_connection", return_value={"base_url": "https://ark.cn-beijing.volces.com/api/v3", "api_key": "k", "endpoint": "ep"}), \
                     patch.object(handler_cls, "_generation_model", return_value="doubao-seedream-5-5-261028"), \
                     patch.object(state.service, "export_review_regeneration_imagegen_package", side_effect=fake_regen_pkg, create=True), \
                     patch.object(handler_cls, "_review_response_payload", return_value={"items": [{"job_id": "job1"}], "summary": {}}):
                    conn.request("POST", "/api/review-regenerate-imagegen", body=json.dumps({}), headers={"Content-Type": "application/json"})
                    rdup = conn.getresponse()
                    rdup_body = json.loads(rdup.read())
                    self.assertEqual(rdup.status, 409)
                    self.assertEqual(rdup_body["code"], "DUPLICATE_GENERATION_PROTECTED")
                conn.close()
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
