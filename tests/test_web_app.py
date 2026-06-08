from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, unquote, urlparse

from PIL import Image

from pet_image_tool.__main__ import main
from pet_image_tool.models import AppConfig
from pet_image_tool.web_app import (
    WebAppState,
    _is_starter_workflow,
    build_api_payload,
    parse_form_data,
    prepare_web_batch_root,
    save_product_view_mapping,
    scan_asset_libraries,
    select_model_thumbnail,
    scan_product_root,
)


def make_image(path: Path, color: str = "blue") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (32, 32), color=color).save(path)


class WebAppTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.model_root = self.root / "模特库"
        self.scene_root = self.root / "推荐场景"
        self.product_root = self.root / "产品原图"
        self.config = AppConfig(
            general_rules_path=self.root / "rules1.md",
            pipeline_rules_path=self.root / "rules2.md",
            product_data_path=self.root / "products.csv",
            model_library_path=self.model_root,
            scene_library_path=self.scene_root,
            output_root=self.root / "outputs",
            log_root=self.root / "logs",
            workflow_template_path=self.root / "workflow.json",
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_scan_asset_libraries_returns_real_model_and_scene_thumbnails(self) -> None:
        make_image(self.model_root / "腊肠犬" / "front.png")
        make_image(self.model_root / "贵宾" / "front.jpg")
        make_image(self.scene_root / "卧室景.jpg")

        libraries = scan_asset_libraries(self.config)

        self.assertEqual([item["name"] for item in libraries["models"]], ["腊肠", "贵宾"])
        self.assertEqual(libraries["models"][0]["label"], "腊肠犬")
        self.assertEqual([item["name"] for item in libraries["scenes"]], ["卧室景"])
        self.assertTrue(libraries["models"][0]["thumbnail"].startswith("/media?path="))
        self.assertTrue(libraries["scenes"][0]["thumbnail"].startswith("/media?path="))

    def test_parse_form_data_handles_fields_and_file_uploads_without_cgi(self) -> None:
        boundary = "----pet-boundary"
        body = (
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="sceneName"\r\n\r\n'
            "浅木客厅\r\n"
            f"--{boundary}\r\n"
            'Content-Disposition: form-data; name="sceneImage"; filename="scene.png"\r\n'
            "Content-Type: image/png\r\n\r\n"
        ).encode("utf-8") + b"fake-image-bytes" + f"\r\n--{boundary}--\r\n".encode("utf-8")

        fields, files = parse_form_data(
            {"content-type": f"multipart/form-data; boundary={boundary}"},
            body,
            self.config.log_root / "web_uploads",
        )

        self.assertEqual(fields["sceneName"], "浅木客厅")
        self.assertIn("sceneImage", files)
        self.assertEqual(files["sceneImage"].read_bytes(), b"fake-image-bytes")

    def test_scan_asset_libraries_uses_scene_folder_name_for_background_files(self) -> None:
        make_image(self.scene_root / "卧室软垫区" / "background.png")
        make_image(self.scene_root / "室内衣帽间" / "background-2.jpg")

        libraries = scan_asset_libraries(self.config)

        self.assertEqual(libraries["scenes"][0]["name"], "卧室软垫区")
        self.assertEqual(libraries["scenes"][1]["name"], "室内衣帽间")

    def test_select_model_thumbnail_prefers_visual_front_pose_without_filename_hint(self) -> None:
        make_image(self.model_root / "泰迪" / "泰迪犬 (1).png")
        make_image(self.model_root / "泰迪" / "泰迪犬 (2).png")
        make_image(self.model_root / "泰迪" / "泰迪犬 (3).png")

        selected = select_model_thumbnail(
            self.model_root / "泰迪",
            classifier=StubVisualClassifier(
                {
                    "泰迪犬 (1).png": ("model", "back"),
                    "泰迪犬 (2).png": ("model", "front"),
                    "泰迪犬 (3).png": ("model", "side"),
                }
            ),
        )

        self.assertEqual(selected.name, "泰迪犬 (2).png")

    def test_scan_asset_libraries_reuses_cached_model_thumbnail_without_visual_classifier(self) -> None:
        make_image(self.model_root / "泰迪" / "泰迪犬 (1).png")
        make_image(self.model_root / "泰迪" / "泰迪犬 (2).png")
        signature = "|".join(
            f"{image.name}:{image.stat().st_size}" for image in sorted((self.model_root / "泰迪").iterdir(), key=lambda item: item.name)
        )
        self.config.log_root.mkdir(parents=True)
        (self.config.log_root / "model_thumbnail_cache.json").write_text(
            json.dumps(
                {
                    "泰迪": {
                        "signature": signature,
                        "thumbnail": str(self.model_root / "泰迪" / "泰迪犬 (2).png"),
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        libraries = scan_asset_libraries(self.config)

        path = parse_qs(urlparse(libraries["models"][0]["thumbnail"]).query)["path"][0]
        self.assertEqual(unquote(path), str(self.model_root / "泰迪" / "泰迪犬 (2).png"))

    def test_scan_asset_libraries_shows_legacy_prompt_library_entries(self) -> None:
        make_image(self.model_root / "泰迪" / "front.png")
        make_image(self.scene_root / "街头" / "background.png")
        (self.model_root / "模特风格解析库.json").write_text(
            json.dumps(
                {
                    "models": {
                        "front": {
                            "positive_prompt": "固定泰迪模特，棕色卷毛",
                            "negative_prompt": "禁止换脸",
                            "style_constraints": "保持体型",
                        }
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (self.scene_root / "场景风格解析库.json").write_text(
            json.dumps(
                {
                    "scenes": {
                        "街头": {
                            "positive_prompt": "固定秋日街头",
                            "negative_prompt": "禁止背景漂移",
                            "style_constraints": "暖色街景",
                        }
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        libraries = scan_asset_libraries(self.config)

        self.assertEqual(libraries["models"][0]["prompt"], "固定泰迪模特，棕色卷毛")
        self.assertEqual(libraries["models"][0]["negative_prompt"], "禁止换脸")
        self.assertEqual(libraries["models"][0]["note"], "保持体型")
        self.assertEqual(libraries["scenes"][0]["prompt"], "固定秋日街头")
        self.assertEqual(libraries["scenes"][0]["negative_prompt"], "禁止背景漂移")
        self.assertEqual(libraries["scenes"][0]["note"], "暖色街景")

    def test_scan_asset_libraries_matches_scene_variant_prompt_keys(self) -> None:
        make_image(self.scene_root / "室内衣帽间-2.jpg")
        (self.scene_root / "场景风格解析库.json").write_text(
            json.dumps(
                {
                    "scenes": {
                        "室内衣帽间#2": {
                            "positive_prompt": "固定衣帽间变体",
                            "negative_prompt": "禁止场景漂移",
                            "style_constraints": "保持衣柜布景",
                        }
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        scene = scan_asset_libraries(self.config)["scenes"][0]

        self.assertEqual(scene["prompt"], "固定衣帽间变体")
        self.assertEqual(scene["negative_prompt"], "禁止场景漂移")

    def test_scan_asset_libraries_returns_manifest_model_prompt_and_view_thumbnails(self) -> None:
        front = self.root / "front.png"
        back = self.root / "back.png"
        side = self.root / "side.png"
        make_image(front)
        make_image(back)
        make_image(side)
        self.config.log_root.mkdir(parents=True)
        self.config.model_library_path.mkdir(parents=True)
        self.config.scene_library_path.mkdir(parents=True)
        self.config.workflow_template_path.write_text("{}", encoding="utf-8")
        state = WebAppState(config=self.config)
        state.service.create_model_preset(
            self.config,
            model_name="三视图贵宾",
            species="dog",
            breed="贵宾",
            note="三视图完整",
            reference_image=front,
            back_image=back,
            side_image=side,
        )

        libraries = scan_asset_libraries(self.config)
        model = libraries["models"][0]

        self.assertEqual(model["id"], "三视图贵宾")
        self.assertEqual(model["name"], "贵宾")
        self.assertTrue(model["prompt"])
        self.assertTrue(model["front"].startswith("/media?path="))
        self.assertTrue(model["back"].startswith("/media?path="))
        self.assertTrue(model["side"].startswith("/media?path="))

    def test_update_model_prompt_persists_manifest_and_scan_payload(self) -> None:
        front = self.root / "front.png"
        make_image(front)
        self.config.log_root.mkdir(parents=True)
        self.config.model_library_path.mkdir(parents=True)
        self.config.scene_library_path.mkdir(parents=True)
        state = WebAppState(config=self.config)
        state.service.create_model_preset(
            self.config,
            model_name="固定贵宾",
            species="dog",
            breed="贵宾",
            note="旧备注",
            reference_image=front,
        )

        state.service.update_model_prompt(
            self.config,
            model_id="固定贵宾",
            positive_prompt="固定贵宾白色卷毛，五官稳定",
            negative_prompt="禁止换脸，禁止改毛色",
            note="新备注",
        )
        libraries = scan_asset_libraries(self.config)

        model = libraries["models"][0]
        self.assertEqual(model["prompt"], "固定贵宾白色卷毛，五官稳定")
        self.assertEqual(model["negative_prompt"], "禁止换脸，禁止改毛色")
        self.assertEqual(model["note"], "新备注")

    def test_update_scene_prompt_persists_manifest_and_scan_payload(self) -> None:
        scene_image = self.root / "scene.png"
        make_image(scene_image)
        self.config.log_root.mkdir(parents=True)
        self.config.model_library_path.mkdir(parents=True)
        self.config.scene_library_path.mkdir(parents=True)
        state = WebAppState(config=self.config)
        state.service.create_scene_preset(
            self.config,
            scene_name="固定衣帽间",
            category="室内",
            note="旧场景",
            image_paths=[scene_image],
        )

        state.service.update_scene_prompt(
            self.config,
            scene_id="固定衣帽间",
            positive_prompt="固定衣帽间，柔和窗光，浅色衣架",
            negative_prompt="禁止背景漂移，禁止杂乱",
            note="新场景",
        )
        libraries = scan_asset_libraries(self.config)

        scene = libraries["scenes"][0]
        self.assertEqual(scene["prompt"], "固定衣帽间，柔和窗光，浅色衣架")
        self.assertEqual(scene["negative_prompt"], "禁止背景漂移，禁止杂乱")
        self.assertEqual(scene["note"], "新场景")

    def test_scan_product_root_reports_required_views_and_missing_assets(self) -> None:
        product = self.product_root / "彩虹流苏小背心"
        make_image(product / "product_front.png")
        make_image(product / "product_back.png")
        make_image(product / "product_side.png")
        make_image(product / "model_front.png")

        products = scan_product_root(self.product_root)

        self.assertEqual(len(products), 1)
        self.assertEqual(products[0]["name"], "彩虹流苏小背心")
        self.assertFalse(products[0]["complete"])
        self.assertEqual(products[0]["missing"], ["model_back", "model_side"])
        self.assertEqual(products[0]["views"]["product_front"]["label"], "正面")
        self.assertTrue(products[0]["views"]["product_front"]["thumbnail"].startswith("/media?path="))

    def test_scan_product_root_infers_named_raw_front_back_side_pairs(self) -> None:
        product = self.product_root / "彩虹流苏小背心"
        for name in ["正面1.JPG", "正面2.JPG", "背面1.JPG", "背面2.JPG", "侧面1.JPG", "侧面2.JPG"]:
            make_image(product / name)

        products = scan_product_root(self.product_root)

        self.assertTrue(products[0]["complete"])
        self.assertEqual(products[0]["source_mode"], "inferred_raw")
        self.assertEqual(products[0]["missing"], [])
        self.assertIn("正面1.JPG", products[0]["views"]["product_front"]["path"])
        self.assertIn("正面2.JPG", products[0]["views"]["model_front"]["path"])

    def test_prepare_web_batch_root_standardizes_inferred_raw_products(self) -> None:
        product = self.product_root / "彩虹流苏小背心"
        for name in ["正面1.JPG", "正面2.JPG", "背面1.JPG", "背面2.JPG", "侧面1.JPG", "侧面2.JPG"]:
            make_image(product / name)

        prepared = prepare_web_batch_root(self.product_root, self.root / "prepared")

        target = prepared / "彩虹流苏小背心"
        self.assertTrue((target / "product_front.png").exists())
        self.assertTrue((target / "model_side.png").exists())

    def test_prepare_web_batch_root_removes_stale_prepared_products(self) -> None:
        product = self.product_root / "豹纹打底衫-粉"
        for name in ["正面1.JPG", "正面2.JPG", "背面1.JPG", "背面2.JPG", "侧面1.JPG", "侧面2.JPG"]:
            make_image(product / name)
        prepared_root = self.root / "prepared"
        stale = prepared_root / "旧产品"
        make_image(stale / "product_front.png")

        prepare_web_batch_root(self.product_root, prepared_root)

        self.assertFalse(stale.exists())
        self.assertTrue((prepared_root / "豹纹打底衫-粉" / "product_front.png").exists())

    def test_scan_product_root_uses_visual_classifier_for_unnamed_raw_images(self) -> None:
        product = self.product_root / "波拉波拉小背心-白"
        for name in ["PIC_5960.JPG", "PIC_5961.JPG", "PIC_4789.JPG", "PIC_4788.JPG", "PIC_4790.JPG", "PIC_5957.JPG"]:
            make_image(product / name)

        products = scan_product_root(
            self.product_root,
            classifier=StubVisualClassifier(
                {
                    "PIC_5960.JPG": ("product", "front"),
                    "PIC_5961.JPG": ("product", "back"),
                    "PIC_4789.JPG": ("product", "side"),
                    "PIC_4788.JPG": ("model", "front"),
                    "PIC_4790.JPG": ("model", "back"),
                    "PIC_5957.JPG": ("model", "side"),
                }
            ),
        )

        self.assertTrue(products[0]["complete"])
        self.assertEqual(products[0]["source_mode"], "visual_ai")
        self.assertIn("PIC_5960.JPG", products[0]["views"]["product_front"]["path"])
        self.assertIn("PIC_4788.JPG", products[0]["views"]["model_front"]["path"])

    def test_scan_product_root_does_not_use_legacy_order_for_unnamed_raw_images(self) -> None:
        product = self.product_root / "波拉波拉小背心-白"
        for name in ["PIC_5960.JPG", "PIC_5961.JPG", "PIC_4789.JPG", "PIC_4788.JPG", "PIC_4790.JPG", "PIC_5957.JPG"]:
            make_image(product / name)

        products = scan_product_root(self.product_root, classifier=FailingVisualClassifier())

        self.assertFalse(products[0]["complete"])
        self.assertEqual(products[0]["source_mode"], "visual_failed")
        self.assertEqual(products[0]["missing"], list(products[0]["views"]))

    def test_scan_product_root_fast_mode_skips_visual_classifier(self) -> None:
        product = self.product_root / "波拉波拉小背心-白"
        for name in ["PIC_5960.JPG", "PIC_5961.JPG", "PIC_4789.JPG", "PIC_4788.JPG", "PIC_4790.JPG", "PIC_5957.JPG"]:
            make_image(product / name)

        products = scan_product_root(self.product_root, use_visual_classifier=False)

        self.assertFalse(products[0]["complete"])
        self.assertEqual(products[0]["source_mode"], "needs_manual_mapping")
        self.assertEqual(products[0]["recognition_error"], "未按标准命名，已跳过视觉识别以保持页面响应")

    def test_saved_product_view_mapping_makes_unnamed_raw_product_complete(self) -> None:
        product = self.product_root / "豹纹打底衫-粉"
        for name in ["PIC_7580.JPG", "PIC_7562.JPG", "PIC_7576.JPG", "PIC_7577.JPG", "PIC_7563.JPG", "PIC_7561.JPG"]:
            make_image(product / name)

        save_product_view_mapping(
            self.product_root,
            "豹纹打底衫-粉",
            {
                "product_front": str(product / "PIC_7580.JPG"),
                "product_back": str(product / "PIC_7562.JPG"),
                "product_side": str(product / "PIC_7576.JPG"),
                "model_front": str(product / "PIC_7577.JPG"),
                "model_back": str(product / "PIC_7563.JPG"),
                "model_side": str(product / "PIC_7561.JPG"),
            },
        )

        products = scan_product_root(self.product_root, use_visual_classifier=False)
        prepared = prepare_web_batch_root(self.product_root, self.root / "prepared")

        self.assertTrue(products[0]["complete"])
        self.assertEqual(products[0]["source_mode"], "manual_mapping")
        self.assertEqual(products[0]["missing"], [])
        self.assertEqual(products[0]["views"]["product_front"]["path"], str(product / "PIC_7580.JPG"))
        self.assertEqual(products[0]["mapping"]["product_front"], str(product / "PIC_7580.JPG"))
        self.assertEqual([item["name"] for item in products[0]["images"]], sorted(item.name for item in product.glob("*.JPG")))
        self.assertTrue((prepared / "豹纹打底衫-粉" / "product_front.png").exists())
        self.assertTrue((prepared / "豹纹打底衫-粉" / "model_side.png").exists())

    def test_save_product_view_mapping_rejects_missing_required_views(self) -> None:
        product = self.product_root / "豹纹打底衫-粉"
        make_image(product / "PIC_7580.JPG")

        with self.assertRaises(ValueError):
            save_product_view_mapping(self.product_root, "豹纹打底衫-粉", {"product_front": str(product / "PIC_7580.JPG")})

    def test_build_api_payload_is_json_serializable(self) -> None:
        make_image(self.model_root / "腊肠犬" / "front.png")
        make_image(self.scene_root / "卧室景.jpg")
        self.config.workflow_template_path.write_text(
            json.dumps({"workflow_id": "starter", "engine_mode": "comfyui_http", "starter_only": True}, ensure_ascii=False),
            encoding="utf-8",
        )
        state = WebAppState(config=self.config)

        payload = build_api_payload(state)

        json.dumps(payload, ensure_ascii=False)
        self.assertEqual(payload["config"]["model_library_path"], str(self.model_root))
        self.assertFalse(payload["workflow_readiness"]["ready"])
        self.assertEqual(payload["workflow_readiness"]["issues"][0]["code"], "STARTER_WORKFLOW_BLOCKED")

    def test_build_api_payload_includes_latest_review_manifest_summary(self) -> None:
        self.config.log_root.mkdir(parents=True)
        (self.config.log_root / "review_manifest.json").write_text(
            json.dumps(
                {
                    "summary": {"total": 4, "pending_review": 3, "needs_regeneration": 1, "passed": False},
                    "items": [],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        state = WebAppState(config=self.config)

        payload = build_api_payload(state)

        self.assertEqual(payload["review"]["summary"]["pending_review"], 3)
        self.assertEqual(payload["review"]["manifest_path"], str(self.config.log_root / "review_manifest.json"))

    def test_web_ui_exposes_review_csv_export_action(self) -> None:
        static_root = Path(__file__).parents[1] / "pet_image_tool" / "web_static"
        html = (static_root / "index.html").read_text(encoding="utf-8")
        script = (static_root / "app.js").read_text(encoding="utf-8")

        self.assertIn("exportCsvButton", html)
        self.assertIn("/api/export-review-csv", script)
        self.assertIn("window.open(payload.csv_url", script)

    def test_web_ui_exposes_workflow_readiness_warning(self) -> None:
        static_root = Path(__file__).parents[1] / "pet_image_tool" / "web_static"
        html = (static_root / "index.html").read_text(encoding="utf-8")
        script = (static_root / "app.js").read_text(encoding="utf-8")

        self.assertIn("workflowSummary", html)
        self.assertIn("workflow_readiness", script)
        self.assertIn("正式工作流未就绪", script)

    def test_web_ui_exposes_asset_management_pages_and_upload_actions(self) -> None:
        static_root = Path(__file__).parents[1] / "pet_image_tool" / "web_static"
        html = (static_root / "index.html").read_text(encoding="utf-8")
        script = (static_root / "app.js").read_text(encoding="utf-8")

        self.assertIn("data-tab=\"modelPage\"", html)
        self.assertIn("data-tab=\"scenePage\"", html)
        self.assertIn("name=\"front\" type=\"file\"", html)
        self.assertIn("name=\"back\" type=\"file\"", html)
        self.assertIn("name=\"side\" type=\"file\"", html)
        self.assertIn("name=\"sceneImage\" type=\"file\"", html)
        self.assertIn("/api/model-create", script)
        self.assertIn("/api/model-delete", script)
        self.assertIn("/api/scene-create", script)
        self.assertIn("/api/scene-delete", script)

    def test_web_ui_exposes_delivery_center_batch_actions_and_prompt_editors(self) -> None:
        static_root = Path(__file__).parents[1] / "pet_image_tool" / "web_static"
        html = (static_root / "index.html").read_text(encoding="utf-8")
        script = (static_root / "app.js").read_text(encoding="utf-8")

        self.assertIn("data-tab=\"deliveryPage\"", html)
        self.assertIn("deliveryProduct", html)
        self.assertIn("batchPreflightButton", html)
        self.assertIn("exportBatchImagegenButton", html)
        self.assertIn("$imagegen 正式出图", html)
        self.assertIn("imagegenOutputRoot", html)
        self.assertIn("data-prompt-positive", script)
        self.assertIn("outputRoot", script)
        self.assertIn("/api/prompt-update", script)
        self.assertIn("/api/batch-preflight", script)
        self.assertIn("/api/export-imagegen-batch", script)
        self.assertIn("/api/delivery-export", script)
        self.assertIn("/api/delivery-validate", script)
        self.assertIn("imagegenBatchStatusButton", html)
        self.assertIn("importImagegenBatchButton", html)
        self.assertIn("/api/imagegen-batch-status", script)
        self.assertIn("/api/imagegen-batch-import", script)

    def test_web_ui_exposes_manual_product_mapping_controls(self) -> None:
        static_root = Path(__file__).parents[1] / "pet_image_tool" / "web_static"
        script = (static_root / "app.js").read_text(encoding="utf-8")

        self.assertIn("/api/product-mapping", script)
        self.assertIn("data-map-view", script)
        self.assertIn("saveProductMapping", script)
        self.assertIn("manual_mapping", script)

    def test_web_run_blocks_starter_workflow_from_production_generation(self) -> None:
        self.config.workflow_template_path.write_text(
            json.dumps({"engine_mode": "comfyui_http", "starter_only": True}, ensure_ascii=False),
            encoding="utf-8",
        )

        self.assertTrue(_is_starter_workflow(self.config.workflow_template_path))

    def test_web_ui_exposes_structured_quality_issue_actions(self) -> None:
        static_root = Path(__file__).parents[1] / "pet_image_tool" / "web_static"
        script = (static_root / "app.js").read_text(encoding="utf-8")

        self.assertIn("/api/review-quality", script)
        self.assertIn("data-quality-issue", script)
        self.assertIn("toggleQualityIssue", script)
        self.assertIn("quality-active", script)
        self.assertIn("product_detail", script)
        self.assertIn("view_anchor", script)

    def test_web_review_cards_show_generation_engine_and_semantic_checks(self) -> None:
        static_root = Path(__file__).parents[1] / "pet_image_tool" / "web_static"
        script = (static_root / "app.js").read_text(encoding="utf-8")

        self.assertIn("generation_engine", script)
        self.assertIn("renderSemanticChecks", script)
        self.assertIn("semanticCheckLabel", script)
        self.assertIn("语义待检", script)

    def test_cli_launches_web_app_with_config_host_and_port(self) -> None:
        argv = [
            "pet_image_tool",
            "--config",
            str(self.root / "app.yaml"),
            "--web",
            "--web-host",
            "0.0.0.0",
            "--web-port",
            "8777",
        ]

        with patch.object(sys, "argv", argv), patch("pet_image_tool.__main__.launch_web_app") as launch:
            main()

        launch.assert_called_once_with(self.root / "app.yaml", host="0.0.0.0", port=8777)

    def test_cli_audits_outputs_and_writes_review_manifest(self) -> None:
        argv = [
            "pet_image_tool",
            "--config",
            str(self.root / "app.yaml"),
            "--audit-outputs",
            "--min-output-width",
            "16",
            "--min-output-height",
            "20",
            "--min-product-similarity",
            "0.42",
        ]

        with patch.object(sys, "argv", argv), patch("pet_image_tool.__main__.load_config", return_value=self.config), patch(
            "pet_image_tool.__main__.PipelineService"
        ) as service_class:
            service = service_class.return_value
            service.audit_outputs.return_value = object()
            service.write_review_manifest.return_value = self.config.log_root / "review_manifest.json"
            service.format_output_audit_report.return_value = "审核报告"
            main()

        service.audit_outputs.assert_called_once_with(
            self.config,
            min_width=16,
            min_height=20,
            min_product_similarity=0.42,
            view_classifier=None,
        )
        service.write_review_manifest.assert_called_once_with(self.config, service.audit_outputs.return_value)

    def test_cli_can_audit_outputs_with_view_anchor_classifier(self) -> None:
        argv = [
            "pet_image_tool",
            "--config",
            str(self.root / "app.yaml"),
            "--audit-outputs",
            "--audit-view-anchors",
        ]

        with patch.object(sys, "argv", argv), patch("pet_image_tool.__main__.load_config", return_value=self.config), patch(
            "pet_image_tool.__main__.PipelineService"
        ) as service_class, patch("pet_image_tool.view_classifier.CLIPViewClassifier") as classifier_class:
            service = service_class.return_value
            service.audit_outputs.return_value = object()
            service.write_review_manifest.return_value = self.config.log_root / "review_manifest.json"
            service.format_output_audit_report.return_value = "审核报告"
            main()

        service.audit_outputs.assert_called_once()
        self.assertIs(service.audit_outputs.call_args.kwargs["view_classifier"], classifier_class.return_value)

    def test_cli_exports_review_manifest_csv(self) -> None:
        csv_path = self.root / "review.csv"
        argv = [
            "pet_image_tool",
            "--config",
            str(self.root / "app.yaml"),
            "--export-review-csv",
            str(csv_path),
        ]

        with patch.object(sys, "argv", argv), patch("pet_image_tool.__main__.load_config", return_value=self.config), patch(
            "pet_image_tool.__main__.PipelineService"
        ) as service_class:
            service = service_class.return_value
            service.export_review_manifest_csv.return_value = csv_path
            main()

        service.export_review_manifest_csv.assert_called_once_with(self.config, csv_path)
        service.audit_outputs.assert_not_called()

    def test_cli_imports_imagegen_output_to_review_manifest(self) -> None:
        image_path = self.root / "imagegen.png"
        argv = [
            "pet_image_tool",
            "--config",
            str(self.root / "app.yaml"),
            "--import-imagegen-output",
            str(image_path),
            "--product",
            "海风条纹T恤",
            "--model-breed",
            "贵宾",
            "--scene-id",
            "秋日街头",
            "--view",
            "front",
            "--input-root",
            str(self.product_root),
            "--imagegen-prompt-summary",
            "product-mockup front view with exact stripe placement",
            "--imagegen-reference-image",
            str(self.product_root / "product_front.png"),
            "--imagegen-reference-image",
            str(self.product_root / "model_front.png"),
        ]

        with patch.object(sys, "argv", argv), patch("pet_image_tool.__main__.load_config", return_value=self.config), patch(
            "pet_image_tool.__main__.PipelineService"
        ) as service_class:
            service = service_class.return_value
            service.import_imagegen_output_to_review.return_value = self.config.log_root / "review_manifest.json"
            main()

        service.import_imagegen_output_to_review.assert_called_once_with(
            self.config,
            product_name="海风条纹T恤",
            model_breed="贵宾",
            scene_id="秋日街头",
            view="front",
            output_path=image_path,
            input_root=self.product_root,
            prompt_summary="product-mockup front view with exact stripe placement",
            reference_images=[self.product_root / "product_front.png", self.product_root / "model_front.png"],
        )

    def test_cli_exports_imagegen_job_package(self) -> None:
        output_path = self.root / "imagegen_jobs.jsonl"
        argv = [
            "pet_image_tool",
            "--config",
            str(self.root / "app.yaml"),
            "--export-imagegen-jobs",
            str(output_path),
            "--product",
            "海风条纹T恤",
            "--input-root",
            str(self.product_root),
            "--max-jobs",
            "2",
        ]

        with patch.object(sys, "argv", argv), patch("pet_image_tool.__main__.load_config", return_value=self.config), patch(
            "pet_image_tool.__main__.PipelineService"
        ) as service_class:
            service = service_class.return_value
            service.export_imagegen_job_package.return_value = output_path
            main()

        service.export_imagegen_job_package.assert_called_once_with(
            self.config,
            input_root=self.product_root,
            product_ref="海风条纹T恤",
            output_path=output_path,
            selection=None,
            max_jobs=2,
            output_root=None,
        )

    def test_cli_exports_imagegen_batch_job_package(self) -> None:
        output_path = self.root / "imagegen_batch_jobs.jsonl"
        batch_root = self.root / "batch"
        argv = [
            "pet_image_tool",
            "--config",
            str(self.root / "app.yaml"),
            "--export-imagegen-jobs",
            str(output_path),
            "--batch-root",
            str(batch_root),
            "--max-jobs",
            "3",
        ]

        with patch.object(sys, "argv", argv), patch("pet_image_tool.__main__.load_config", return_value=self.config), patch(
            "pet_image_tool.__main__.PipelineService"
        ) as service_class:
            service = service_class.return_value
            service.export_imagegen_batch_job_package.return_value = output_path
            main()

        service.export_imagegen_batch_job_package.assert_called_once_with(
            self.config,
            batch_root=batch_root,
            output_path=output_path,
            selection=None,
            max_jobs=3,
            output_root=None,
        )

    def test_cli_exports_delivery_package(self) -> None:
        output_root = self.root / "delivery"
        argv = [
            "pet_image_tool",
            "--config",
            str(self.root / "app.yaml"),
            "--export-delivery-package",
            str(output_root),
            "--product",
            "海风条纹T恤",
            "--model-breed",
            "贵宾",
        ]

        with patch.object(sys, "argv", argv), patch("pet_image_tool.__main__.load_config", return_value=self.config), patch(
            "pet_image_tool.__main__.PipelineService"
        ) as service_class:
            service = service_class.return_value
            service.export_delivery_package.return_value = output_root
            main()

        service.export_delivery_package.assert_called_once_with(
            self.config,
            product_name="海风条纹T恤",
            model_breed="贵宾",
            output_root=output_root,
        )

    def test_cli_validates_delivery_package(self) -> None:
        package_root = self.root / "delivery"
        argv = [
            "pet_image_tool",
            "--config",
            str(self.root / "app.yaml"),
            "--validate-delivery-package",
            str(package_root),
        ]

        with patch.object(sys, "argv", argv), patch("pet_image_tool.__main__.load_config", return_value=self.config), patch(
            "pet_image_tool.__main__.PipelineService"
        ) as service_class:
            service = service_class.return_value
            service.validate_delivery_package.return_value.passed = True
            service.validate_delivery_package.return_value.item_count = 6
            service.validate_delivery_package.return_value.file_count = 10
            service.validate_delivery_package.return_value.issues = []
            main()

        service.validate_delivery_package.assert_called_once_with(package_root)

    def test_cli_regenerates_review_items_with_output_thresholds(self) -> None:
        argv = [
            "pet_image_tool",
            "--config",
            str(self.root / "app.yaml"),
            "--regenerate-review-items",
            "--min-output-width",
            "16",
            "--min-output-height",
            "20",
            "--audit-view-anchors",
        ]

        with patch.object(sys, "argv", argv), patch("pet_image_tool.__main__.load_config", return_value=self.config), patch(
            "pet_image_tool.__main__.PipelineService"
        ) as service_class, patch("pet_image_tool.view_classifier.CLIPViewClassifier") as classifier_class:
            service = service_class.return_value
            service.regenerate_review_items.return_value.total = 1
            service.regenerate_review_items.return_value.succeeded = 1
            service.regenerate_review_items.return_value.failed = 0
            main()

        service.regenerate_review_items.assert_called_once()
        args, kwargs = service.regenerate_review_items.call_args
        self.assertEqual(args[0], self.config)
        self.assertEqual(kwargs["min_width"], 16)
        self.assertEqual(kwargs["min_height"], 20)
        self.assertIs(kwargs["view_classifier"], classifier_class.return_value)

    def test_cli_can_regenerate_auto_failed_review_items(self) -> None:
        argv = [
            "pet_image_tool",
            "--config",
            str(self.root / "app.yaml"),
            "--regenerate-review-items",
            "--include-auto-failed-review-items",
        ]

        with patch.object(sys, "argv", argv), patch("pet_image_tool.__main__.load_config", return_value=self.config), patch(
            "pet_image_tool.__main__.PipelineService"
        ) as service_class:
            service = service_class.return_value
            service.regenerate_review_items.return_value.total = 2
            service.regenerate_review_items.return_value.succeeded = 2
            service.regenerate_review_items.return_value.failed = 0
            main()

        self.assertTrue(service.regenerate_review_items.call_args.kwargs["include_auto_failed"])

    def test_cli_can_preview_review_regeneration_plan(self) -> None:
        argv = [
            "pet_image_tool",
            "--config",
            str(self.root / "app.yaml"),
            "--preview-review-regeneration",
            "--include-auto-failed-review-items",
            "--max-review-regeneration-items",
            "1",
        ]

        with patch.object(sys, "argv", argv), patch("pet_image_tool.__main__.load_config", return_value=self.config), patch(
            "pet_image_tool.__main__.PipelineService"
        ) as service_class:
            service = service_class.return_value
            service.preview_review_regeneration_plan.return_value = object()
            service.format_review_regeneration_plan.return_value = "重出预览"
            main()

        service.preview_review_regeneration_plan.assert_called_once_with(self.config, include_auto_failed=True, max_items=1)
        service.regenerate_review_items.assert_not_called()

    def test_cli_runs_readiness_check_for_single_product(self) -> None:
        argv = [
            "pet_image_tool",
            "--config",
            str(self.root / "app.yaml"),
            "--readiness-check",
            "--product",
            "彩虹流苏小背心",
            "--input-root",
            str(self.product_root),
        ]

        with patch.object(sys, "argv", argv), patch("pet_image_tool.__main__.load_config", return_value=self.config), patch(
            "pet_image_tool.__main__.PipelineService"
        ) as service_class:
            service = service_class.return_value
            service.readiness_check.return_value = object()
            service.format_readiness_report.return_value = "生产就绪: 否"
            main()

        service.readiness_check.assert_called_once_with(self.config, self.product_root, "彩虹流苏小背心", selection=None)

    def test_cli_single_run_passes_max_jobs_for_smoke_generation(self) -> None:
        argv = [
            "pet_image_tool",
            "--config",
            str(self.root / "app.yaml"),
            "--product",
            "彩虹流苏小背心",
            "--input-root",
            str(self.product_root),
            "--max-jobs",
            "1",
        ]

        with patch.object(sys, "argv", argv), patch("pet_image_tool.__main__.load_config", return_value=self.config), patch(
            "pet_image_tool.__main__.PipelineService"
        ) as service_class:
            service = service_class.return_value
            service.run.return_value.total = 1
            service.run.return_value.succeeded = 1
            service.run.return_value.failed = 0
            main()

        service.run.assert_called_once_with(self.config, self.product_root, "彩虹流苏小背心", selection=None, max_jobs=1)

    def test_cli_builds_asset_prompt_libraries(self) -> None:
        argv = ["pet_image_tool", "--config", str(self.root / "app.yaml"), "--build-asset-libraries"]

        with patch.object(sys, "argv", argv), patch("pet_image_tool.__main__.load_config", return_value=self.config), patch(
            "pet_image_tool.__main__.PipelineService"
        ) as service_class:
            service = service_class.return_value
            service.build_asset_prompt_libraries.return_value.models_added = 2
            service.build_asset_prompt_libraries.return_value.scenes_added = 3
            service.build_asset_prompt_libraries.return_value.models_total = 5
            service.build_asset_prompt_libraries.return_value.scenes_total = 8
            service.build_asset_prompt_libraries.return_value.model_library_path = self.model_root / "模特风格解析库.json"
            service.build_asset_prompt_libraries.return_value.scene_library_path = self.scene_root / "场景风格解析库.json"
            main()

        service.build_asset_prompt_libraries.assert_called_once_with(self.config)

    def test_cli_switches_to_openai_image_workflow(self) -> None:
        config_path = self.root / "app.yaml"
        config_path.write_text(json.dumps({"workflow_template_path": "old.json"}), encoding="utf-8")
        argv = ["pet_image_tool", "--config", str(config_path), "--use-openai-image-workflow"]

        with patch.object(sys, "argv", argv), patch("pet_image_tool.__main__.switch_workflow_template") as switch:
            main()

        switch.assert_called_once()
        self.assertTrue(str(switch.call_args.args[1]).endswith("workflows/openai_image_edit_pet_scene.json"))


if __name__ == "__main__":
    unittest.main()


class StubVisualClassifier:
    def __init__(self, mapping: dict[str, tuple[str, str]]) -> None:
        self.mapping = mapping

    def classify_bundle(self, images):
        by_name = {image.name: image for image in images}
        return {
            "subjects": {
                str(by_name[name]): {
                    "subject": subject,
                    "view": view,
                    "score": 0.92,
                    "subject_score": 0.93,
                    "decision_source": "stub_visual",
                }
                for name, (subject, view) in self.mapping.items()
            }
        }


class FailingVisualClassifier:
    def classify_bundle(self, images):
        raise RuntimeError("visual classifier unavailable")
