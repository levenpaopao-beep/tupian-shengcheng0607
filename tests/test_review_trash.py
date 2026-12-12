import json
import os
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib import error as urlerror, request

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pet_image_tool.models import AppConfig
from pet_image_tool.review_trash import (
    REVIEW_TRASH_RETENTION_HOURS,
    REVIEW_TRASH_RETENTION_SECONDS,
    list_review_trash_entries,
    move_review_item_to_trash,
    purge_expired_review_trash,
    restore_review_trash_entry,
    review_trash_files_dir,
)
from pet_image_tool.web_app import WebAppState, _make_handler


def _make_sample_jpg(path: Path, color: tuple[int, int, int] = (80, 140, 220)) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 64), color).save(path, format="JPEG", quality=90)


def _http_json(url: str, *, method: str = "GET", body: dict | None = None, cookie: str = "") -> tuple[int, dict]:
    data = json.dumps(body).encode("utf-8") if body is not None else None
    headers = {}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if cookie:
        headers["Cookie"] = cookie
    req = request.Request(url, data=data, headers=headers, method=method)
    try:
        with request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urlerror.HTTPError as exc:
        raw = exc.read().decode("utf-8", errors="replace")
        try:
            payload = json.loads(raw)
        except Exception:
            payload = {"raw": raw}
        return exc.code, payload


class ReviewTrashUnitTests(unittest.TestCase):
    def test_move_restore_conflict_and_36h_expiry(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            log_root = root / "logs"
            out_file = root / "outputs" / "新迷彩卫衣+001.jpg"
            _make_sample_jpg(out_file)

            item = {
                "job_id": "imagegen-test-1",
                "product_name": "新迷彩卫衣",
                "model_breed": "马尔济斯",
                "scene_id": "床边背景",
                "view": "front",
                "output_path": str(out_file),
                "review_status": "pending_review",
            }
            t0 = 1_800_000_000.0
            entry = move_review_item_to_trash(
                log_root,
                item,
                deleted_by_user_id=5,
                deleted_by_username="小琴",
                operator_user_id=5,
                operator_username="小琴",
                downloaded_before_delete=False,
                now_ts=t0,
            )
            self.assertIsNotNone(entry)
            self.assertFalse(out_file.exists())
            trash_file = Path(entry["trash_path"])
            self.assertTrue(trash_file.is_file())
            self.assertEqual(REVIEW_TRASH_RETENTION_HOURS, 36)

            # Still valid at 35h59m
            still_valid = list_review_trash_entries(log_root, now_ts=t0 + REVIEW_TRASH_RETENTION_SECONDS - 60)
            self.assertEqual(len(still_valid), 1)
            self.assertEqual(still_valid[0]["remaining_seconds"], 60)

            # Create a conflicting file at original path -> restore must NOT overwrite it
            _make_sample_jpg(out_file, color=(200, 10, 10))
            restored = restore_review_trash_entry(log_root, entry["trash_id"], now_ts=t0 + 120)
            self.assertIsNotNone(restored)
            restored_path = Path(restored["restored_path"])
            self.assertNotEqual(restored_path, out_file)
            self.assertTrue(restored_path.is_file())
            self.assertTrue(out_file.is_file())
            self.assertEqual(restored["item"]["output_path"], str(restored_path))
            self.assertEqual(list_review_trash_entries(log_root, now_ts=t0 + 120), [])

            # Expiry test: item older than 36h + orphan file older than 36h are purged permanently
            out_file2 = root / "outputs" / "新迷彩卫衣+002.jpg"
            _make_sample_jpg(out_file2)
            entry2 = move_review_item_to_trash(
                log_root,
                {**item, "job_id": "imagegen-test-2", "output_path": str(out_file2)},
                now_ts=t0,
            )
            trash_file2 = Path(entry2["trash_path"])
            orphan = review_trash_files_dir(log_root) / "orphan-old.jpg"
            _make_sample_jpg(orphan)
            os.utime(orphan, (t0, t0))

            stats = purge_expired_review_trash(log_root, now_ts=t0 + REVIEW_TRASH_RETENTION_SECONDS + 1)
            self.assertEqual(stats["expired_count"], 1)
            self.assertEqual(stats["orphan_count"], 1)
            self.assertEqual(stats["remaining_count"], 0)
            self.assertFalse(trash_file2.exists())
            self.assertFalse(orphan.exists())


class ReviewTrashHttpE2ETests(unittest.TestCase):
    def _make_config(self, root: Path) -> AppConfig:
        cfg = AppConfig(
            general_rules_path=root / "rules1.md",
            pipeline_rules_path=root / "rules2.md",
            product_data_path=root / "products.csv",
            model_library_path=root / "models",
            scene_library_path=root / "scenes",
            output_root=root / "outputs",
            log_root=root / "logs",
            workflow_template_path=root / "workflow.json",
        )
        for d in (cfg.model_library_path, cfg.scene_library_path, cfg.output_root, cfg.log_root):
            d.mkdir(parents=True, exist_ok=True)
        return cfg

    def test_delete_to_trash_preview_and_restore_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = self._make_config(root)

            img1 = cfg.output_root / "新迷彩卫衣" / "新迷彩卫衣+001.jpg"
            img2 = cfg.output_root / "新迷彩卫衣" / "新迷彩卫衣+002.jpg"
            _make_sample_jpg(img1)
            _make_sample_jpg(img2)

            manifest = {
                "items": [
                    {
                        "job_id": "imagegen-e2e-1",
                        "product_name": "新迷彩卫衣",
                        "model_breed": "马尔济斯",
                        "model_label": "马尔济斯",
                        "scene_id": "床边背景",
                        "view": "front",
                        "output_path": str(img1),
                        "review_status": "pending_review",
                    },
                    {
                        "job_id": "imagegen-e2e-2",
                        "product_name": "新迷彩卫衣",
                        "model_breed": "马尔济斯",
                        "model_label": "马尔济斯",
                        "scene_id": "床边背景",
                        "view": "side",
                        "output_path": str(img2),
                        "review_status": "pending_review",
                    },
                ],
                "summary": {"total": 2, "pending_review": 2},
            }
            (cfg.log_root / "review_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

            state = WebAppState(config=cfg)
            server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state))
            port = server.server_address[1]
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{port}"
            try:
                # 1. Delete 2 review images -> moved to 36h recycle bin
                code, res = _http_json(
                    f"{base}/api/review-delete-files",
                    method="POST",
                    body={"jobIds": ["imagegen-e2e-1", "imagegen-e2e-2"]},
                )
                self.assertEqual(code, 200)
                self.assertTrue(res["ok"])
                self.assertEqual(res["deleted_count"], 2)
                self.assertEqual(res["trashed_count"], 2)
                self.assertEqual(res["trash_count"], 2)
                self.assertEqual(res["retention_hours"], 36)
                self.assertEqual(len(res["review"]["items"]), 0)
                self.assertFalse(img1.exists())
                self.assertFalse(img2.exists())

                # 2. List recycle bin -> 2 items with preview URLs
                code, trash = _http_json(f"{base}/api/review-trash")
                self.assertEqual(code, 200)
                self.assertEqual(trash["retention_hours"], 36)
                self.assertEqual(trash["count"], 2)
                trash_ids = [row["trash_id"] for row in trash["items"]]

                # 3. Preview endpoint returns valid JPEG thumbnail
                with request.urlopen(f"{base}{trash['items'][0]['preview_url']}", timeout=10) as resp:
                    self.assertEqual(resp.status, 200)
                    self.assertEqual(resp.headers.get("Content-Type"), "image/jpeg")
                    preview_bytes = resp.read()
                    self.assertTrue(preview_bytes.startswith(b"\xff\xd8"))

                # 4. Restore both images -> back on disk and back in review list
                code, restored = _http_json(
                    f"{base}/api/review-trash-restore",
                    method="POST",
                    body={"trashIds": trash_ids},
                )
                self.assertEqual(code, 200)
                self.assertTrue(restored["ok"])
                self.assertEqual(restored["restored_count"], 2)
                self.assertEqual(restored["trash_count"], 0)
                self.assertEqual(len(restored["review"]["items"]), 2)
                self.assertTrue(img1.is_file())
                self.assertTrue(img2.is_file())

                # 5. Re-checking /api/review confirms persistence
                code, rev = _http_json(f"{base}/api/review")
                self.assertEqual(code, 200)
                self.assertEqual(len(rev["review"]["items"]), 2)
                self.assertEqual(rev["trash_count"], 0)
            finally:
                server.shutdown()
                server.server_close()

    def test_account_mode_isolation_prevents_cross_user_trash_access(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cfg = self._make_config(root)
            img = cfg.output_root / "5-小琴" / "新迷彩卫衣+001.jpg"
            _make_sample_jpg(img)
            entry = move_review_item_to_trash(
                cfg.log_root,
                {
                    "job_id": "imagegen-priv-1",
                    "product_name": "新迷彩卫衣",
                    "model_breed": "马尔济斯",
                    "scene_id": "床边背景",
                    "view": "front",
                    "output_path": str(img),
                    "review_status": "pending_review",
                },
                deleted_by_user_id=5,
                deleted_by_username="小琴",
                operator_user_id=5,
                operator_username="小琴",
            )
            self.assertIsNotNone(entry)
            trash_id = entry["trash_id"]

            # Test handler permission helper directly under account mode
            handler_cls = _make_handler(WebAppState(config=cfg))
            fake = object.__new__(handler_cls)
            fake._account_mode_enabled = lambda: True
            fake._admin_can_manage_user = lambda uid: True

            # Unauthenticated -> denied
            fake._current_user = lambda: None
            self.assertFalse(fake._current_user_can_access_review_trash_entry(entry))

            # Another operator (#4 胡娟) -> denied
            fake._current_user = lambda: {"id": 4, "username": "胡娟", "role": "operator"}
            self.assertFalse(fake._current_user_can_access_review_trash_entry(entry))
            self.assertEqual(fake._review_trash_response_payload(purge=False)["count"], 0)

            # Owner (#5 小琴) -> allowed
            fake._current_user = lambda: {"id": 5, "username": "小琴", "role": "operator"}
            self.assertTrue(fake._current_user_can_access_review_trash_entry(entry))
            self.assertEqual(fake._review_trash_response_payload(purge=False)["count"], 1)

            # Admin (#1) -> allowed
            fake._current_user = lambda: {"id": 1, "username": "admin", "role": "admin"}
            self.assertTrue(fake._current_user_can_access_review_trash_entry(entry))
            self.assertEqual(fake._review_trash_response_payload(purge=False)["items"][0]["trash_id"], trash_id)


if __name__ == "__main__":
    unittest.main()
