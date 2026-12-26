import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pet_image_tool import scene_access
from pet_image_tool.web_app import (
    _is_official_ark_endpoint,
    _resolve_generation_model,
    _validate_ark_api_key,
)


class SceneAccessAndSecurityTests(unittest.TestCase):
    def test_private_scene_isolation_same_name_and_alias(self):
        with tempfile.TemporaryDirectory() as tmp:
            scene_root = Path(tmp) / "scenes"
            scene_root.mkdir(parents=True, exist_ok=True)
            accounts = [
                {"id": 1, "username": "leven", "role": "admin", "status": "active"},
                {"id": 2, "username": "小琴", "role": "manager", "status": "active"},
                {"id": 3, "username": "胡娟", "role": "manager", "status": "active"},
            ]
            s1, _ = scene_access.reserve_new_scene_access(
                scene_root, "新中式客厅", scope="exclusive", owner_user_id=2, owner_username="小琴", assignment_source="owner"
            )
            s2, _ = scene_access.reserve_new_scene_access(
                scene_root, "新中式客厅", scope="exclusive", owner_user_id=3, owner_username="胡娟", assignment_source="admin"
            )
            s3, _ = scene_access.reserve_new_scene_access(
                scene_root, "公园草坪", scope="shared", assignment_source="admin"
            )
            # Legacy 小王 directory prefix should bind to 小琴 (id=2) cleanly
            scenes = [
                {"id": s1, "name": s1, "label": "新中式客厅"},
                {"id": s2, "name": s2, "label": "新中式客厅"},
                {"id": s3, "name": s3, "label": "公园草坪"},
                {"id": "小王-户外阳光", "name": "小王-户外阳光", "label": "小王-户外阳光"},
            ]

            admin_vis = scene_access.decorate_visible_scenes(scene_root, scenes, accounts, accounts[0])
            self.assertEqual(len(admin_vis), 4)
            codes = [item["scene_code"] for item in admin_vis]
            self.assertEqual(len(set(codes)), 4)

            xiaoqin_vis = scene_access.decorate_visible_scenes(scene_root, scenes, accounts, accounts[1])
            self.assertEqual([x["id"] for x in xiaoqin_vis], [s1, s3, "小王-户外阳光"])
            self.assertTrue(all(x["owner_username"] == "小琴" for x in xiaoqin_vis if x["access_scope"] == "exclusive"))

            hujuan_vis = scene_access.decorate_visible_scenes(scene_root, scenes, accounts, accounts[2])
            self.assertEqual([x["id"] for x in hujuan_vis], [s2, s3])

            # Unknown scope defaults to deny (Dec 4 security fix)
            self.assertFalse(scene_access.can_view_scene({"scope": "unknown", "owner_user_id": 2}, accounts[1]))
            self.assertTrue(scene_access.can_permanently_delete_scene({"scope": "exclusive", "owner_user_id": 2}, accounts[1]))
            self.assertFalse(scene_access.can_permanently_delete_scene({"scope": "exclusive", "owner_user_id": 2}, accounts[2]))
            self.assertFalse(scene_access.can_permanently_delete_scene({"scope": "shared", "owner_user_id": None}, accounts[1]))

    def test_corrupt_registry_raises_explicit_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            scene_root = Path(tmp) / "scenes"
            scene_root.mkdir(parents=True, exist_ok=True)
            (scene_root / scene_access.REGISTRY_FILENAME).write_text("{broken json", encoding="utf-8")
            with self.assertRaises(RuntimeError):
                scene_access._load_registry(scene_root)

    def test_ark_ssrf_guard_and_seedream55_resolution(self):
        self.assertTrue(_is_official_ark_endpoint("https://ark.cn-beijing.volces.com/api/v3/images/generations"))
        self.assertFalse(_is_official_ark_endpoint("http://ark.cn-beijing.volces.com/api/v3/images/generations"))
        self.assertFalse(_is_official_ark_endpoint("https://127.0.0.1:8080/api/v3/images/generations"))
        self.assertFalse(_is_official_ark_endpoint("https://evil.example.com/api/v3/images/generations"))
        res = _validate_ark_api_key("test-key-1234567890", endpoint="https://evil.example.com/api/v3/images/generations")
        self.assertEqual(res["status"], "invalid_endpoint")
        self.assertEqual(_resolve_generation_model("ark", "doubao-seedream-5-5-261028", "ep-old"), "doubao-seedream-5-5-261028")
        self.assertEqual(_resolve_generation_model("ark", "account", "ep-old"), "ep-old")

    def test_unified_design_system_css_and_html_wiring(self):
        static_dir = ROOT / "pet_image_tool" / "web_static"
        html = (static_dir / "index.html").read_text(encoding="utf-8")
        css = (static_dir / "design-system-ai.css").read_text(encoding="utf-8")
        review_js = (static_dir / "review-layout.js").read_text(encoding="utf-8")
        app_js = (static_dir / "app.js").read_text(encoding="utf-8")
        self.assertIn('/static/design-system-ai.css?v=20261207-v2', html)
        self.assertNotIn("petcircle-dog-purple.png", html)
        self.assertNotIn("directorySettingsDialog", html)
        self.assertNotIn("directoryPickerDialog", html)
        self.assertNotIn("/Users/levenwong", html)
        self.assertNotIn('data-info-tab="newAccount"', html)
        self.assertIn('id="batchApproveReviewButton"', html)
        self.assertIn('查看模特库</button>', html)
        self.assertIn('<button class="manager-entry" type="button" data-open-tab="scenePage">管理场景</button>', html)
        self.assertIn("--ai-primary: #2563eb;", css)
        self.assertIn("aspect-ratio: 3 / 4 !important;", css)
        self.assertNotIn('>ⓘ</summary>', review_js)
        self.assertNotIn('>ⓘ</summary>', app_js)
        self.assertNotIn("layout-expand-products", review_js)
        self.assertNotIn("账号管理", review_js)
        self.assertIn("data-command-action", review_js)
        self.assertIn("/api/review-status-bulk", app_js)
        self.assertNotIn('或点击“全选重出”', app_js)
        self.assertNotIn('button.textContent = "刷新全部任务"', app_js)
        web_app_src = (ROOT / "pet_image_tool" / "web_app.py").read_text(encoding="utf-8")
        self.assertIn('"/api/review-status-bulk"', web_app_src)
        self.assertIn("def _update_review_status_bulk", web_app_src)

    def test_review_delete_guard_and_more_menu_autoclose(self):
        static_dir = ROOT / "pet_image_tool" / "web_static"
        html = (static_dir / "index.html").read_text(encoding="utf-8")
        review_js = (static_dir / "review-layout.js").read_text(encoding="utf-8")
        review_css = (static_dir / "review-layout.css").read_text(encoding="utf-8")
        app_js = (static_dir / "app.js").read_text(encoding="utf-8")

        # Prominent red delete confirmation modal with checkbox ack & switch-to-download escape hatch
        self.assertIn('id="reviewDeleteConfirmDialog"', html)
        self.assertIn('id="reviewDeleteConfirmAck"', html)
        self.assertIn('id="switchToDownloadFromDelete"', html)
        self.assertIn('id="submitReviewDeleteConfirm"', html)
        self.assertIn('id="openReviewTrashButton"', html)
        self.assertIn('id="reviewTrashDialog"', html)
        self.assertIn('注意：这是删除操作，不是下载！', html)
        self.assertIn('保留 36 小时', html)
        self.assertIn('/static/app.js?v=20261212-trash-36h', html)
        self.assertIn('/static/review-layout.js?v=20261212-trash-36h', html)
        self.assertIn('/static/review-layout.css?v=20261212-trash-36h', html)

        # App logic routes deleteSelectedReviewImages through custom modal & supports download redirect & trash restore
        self.assertIn("function confirmDeleteSelectedReviewImages(items)", app_js)
        self.assertIn('if (decision === "download")', app_js)
        self.assertIn("els.submitReviewDeleteConfirm.disabled = !els.reviewDeleteConfirmAck.checked;", app_js)
        self.assertIn("/api/review-trash", app_js)
        self.assertIn("/api/review-trash-restore", app_js)

        # "更多操作" menu places non-destructive action first and auto-closes
        self.assertIn("['regenerateButton', 'deleteSelectedReviewButton', 'deleteAllReviewButton']", review_js)
        self.assertIn("const closeReviewMore = () => { more.open = false; };", review_js)
        self.assertIn("closeReviewMore();", review_js)

        # High-contrast red modal styling & recycle bin dialog styling
        self.assertIn("body #reviewDeleteConfirmDialog{z-index:1450;}", review_css)
        self.assertIn("body #reviewTrashDialog{z-index:1350;}", review_css)
        self.assertIn(".review-delete-danger-btn{background:#dc2626!important;", review_css)

    def test_product_folder_dropzone_and_batch_upload(self):
        static_dir = ROOT / "pet_image_tool" / "web_static"
        app_js = (static_dir / "app.js").read_text(encoding="utf-8")
        review_css = (static_dir / "review-layout.css").read_text(encoding="utf-8")

        self.assertIn("function ensureProductUploadDropzone()", app_js)
        self.assertIn("function normalizeProductUploadFiles(", app_js)
        self.assertIn("function planProductUploadBatches(", app_js)
        self.assertIn("async function extractDroppedProductEntries(", app_js)
        self.assertIn("state.uploadingProductFolders", app_js)
        self.assertIn("PRODUCT_UPLOAD_BATCH_MAX_BYTES = 20 * 1024 * 1024", app_js)
        self.assertIn("PRODUCT_UPLOAD_BATCH_MAX_FILES = 30", app_js)
        self.assertIn("#workspaceShell.review-first .product-upload-dropzone{", review_css)
        self.assertIn("var(--ai-primary-soft)", review_css)
        self.assertIn("var(--ai-control-border)", review_css)
        self.assertNotIn("<p", app_js.split("function ensureProductUploadDropzone()", 1)[1].split("async function uploadProductFolder", 1)[0])


if __name__ == "__main__":
    unittest.main()
