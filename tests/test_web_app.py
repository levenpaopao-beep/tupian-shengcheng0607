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
    build_api_payload,
    prepare_web_batch_root,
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

        self.assertEqual([item["name"] for item in libraries["models"]], ["腊肠犬", "贵宾"])
        self.assertEqual([item["name"] for item in libraries["scenes"]], ["卧室景"])
        self.assertTrue(libraries["models"][0]["thumbnail"].startswith("/media?path="))
        self.assertTrue(libraries["scenes"][0]["thumbnail"].startswith("/media?path="))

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

    def test_build_api_payload_is_json_serializable(self) -> None:
        make_image(self.model_root / "腊肠犬" / "front.png")
        make_image(self.scene_root / "卧室景.jpg")
        state = WebAppState(config=self.config)

        payload = build_api_payload(state)

        json.dumps(payload, ensure_ascii=False)
        self.assertEqual(payload["config"]["model_library_path"], str(self.model_root))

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
        ]

        with patch.object(sys, "argv", argv), patch("pet_image_tool.__main__.load_config", return_value=self.config), patch(
            "pet_image_tool.__main__.PipelineService"
        ) as service_class:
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
        ]

        with patch.object(sys, "argv", argv), patch("pet_image_tool.__main__.load_config", return_value=self.config), patch(
            "pet_image_tool.__main__.PipelineService"
        ) as service_class:
            service = service_class.return_value
            service.preview_review_regeneration_plan.return_value = object()
            service.format_review_regeneration_plan.return_value = "重出预览"
            main()

        service.preview_review_regeneration_plan.assert_called_once_with(self.config, include_auto_failed=True)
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
