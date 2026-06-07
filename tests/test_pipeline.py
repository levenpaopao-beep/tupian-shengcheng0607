from __future__ import annotations

import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse

from PIL import Image

from pet_image_tool.batch import discover_product_inputs
from pet_image_tool.bootstrap import bootstrap_workspace
from pet_image_tool.comfyui import (
    ComfyUIHealth,
    check_comfyui_endpoint,
    list_comfyui_checkpoints,
    switch_workflow_template,
)
from pet_image_tool.prepare import PreparedInputBundle, prepare_product_folder
from pet_image_tool.workflow_scaffold import build_starter_comfyui_template
from pet_image_tool.archive import ArchiveService
from pet_image_tool.asset_registry import AssetRegistry
from pet_image_tool.compliance import ComplianceValidator
from pet_image_tool.models import AppConfig, ProductRecord, RenderJob, RuleSet
from pet_image_tool.planner import JobPlanner
from pet_image_tool.product_catalog import ProductCatalog
from pet_image_tool.rule_loader import RuleLoader
from pet_image_tool.run_manager import RunManager
from pet_image_tool.service import PipelineService
from pet_image_tool.workflow import WorkflowAdapter


def make_image(path: Path, color: str) -> None:
    Image.new("RGB", (32, 32), color=color).save(path)


class StubBundleClassifier:
    def __init__(self, mapping: dict[str, tuple[str, str, float]]) -> None:
        self.mapping = mapping

    def classify_bundle(self, images):
        by_name = {path.name: path for path in images}
        subjects = {}
        for name, (subject, view, score) in self.mapping.items():
            subjects[str(by_name[name])] = {
                "subject": subject,
                "view": view,
                "score": score,
                "subject_score": score,
                "decision_source": "stub",
            }
        return {"subjects": subjects}


class PipelineTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.root = Path(self.temp_dir.name)
        self.rules_dir = self.root / "rules"
        self.rules_dir.mkdir()
        fixtures = Path(__file__).parent / "fixtures" / "rules"
        (self.rules_dir / "general_rules.md").write_text(
            (fixtures / "general_rules.md").read_text(encoding="utf-8"),
            encoding="utf-8",
        )
        (self.rules_dir / "pipeline_rules.md").write_text(
            (fixtures / "pipeline_rules.md").read_text(encoding="utf-8"),
            encoding="utf-8",
        )

        self.product_csv = self.root / "products.csv"
        with self.product_csv.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(
                fh,
                fieldnames=["product_id", "product_name", "category", "subcategory", "style", "festival"],
            )
            writer.writeheader()
            writer.writerow(
                {
                    "product_id": "SKU-001",
                    "product_name": "海风条纹T恤",
                    "category": "春夏休闲上衣",
                    "subcategory": "春夏T恤",
                    "style": "清新居家",
                    "festival": "",
                }
            )
            writer.writerow(
                {
                    "product_id": "SKU-002",
                    "product_name": "法斗禁用连体",
                    "category": "连体&背带",
                    "subcategory": "四角连体/背带裤",
                    "style": "软萌童趣",
                    "festival": "",
                }
            )

        self.model_root = self.root / "models"
        self.scene_root = self.root / "scenes"
        self.input_root = self.root / "inputs"
        self.output_root = self.root / "outputs"
        self.log_root = self.root / "logs"
        self.workflow_root = self.root / "workflows"
        for folder in [
            self.model_root / "dog" / "腊肠" / "dachshund-main",
            self.model_root / "dog" / "贵宾" / "poodle-main",
            self.model_root / "cat" / "德文猫" / "devon-main",
            self.scene_root / "阳台绿植",
            self.scene_root / "沙滩度假",
            self.input_root,
            self.output_root,
            self.log_root,
            self.workflow_root,
        ]:
            folder.mkdir(parents=True, exist_ok=True)

        for model_path, species, breed in [
            (self.model_root / "dog" / "腊肠" / "dachshund-main", "dog", "腊肠"),
            (self.model_root / "dog" / "贵宾" / "poodle-main", "dog", "贵宾"),
            (self.model_root / "cat" / "德文猫" / "devon-main", "cat", "德文猫"),
        ]:
            (model_path / "manifest.json").write_text(
                json.dumps(
                    {
                        "model_id": model_path.name,
                        "species": species,
                        "breed": breed,
                        "label": f"{breed}固定模特",
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            make_image(model_path / "reference.png", "blue")

        for scene_name in ["阳台绿植", "沙滩度假"]:
            scene_dir = self.scene_root / scene_name
            (scene_dir / "manifest.json").write_text(
                json.dumps({"scene_id": scene_name, "label": scene_name}, ensure_ascii=False),
                encoding="utf-8",
            )
            make_image(scene_dir / "background.png", "green")

        for view, color in [
            ("product_front", "red"),
            ("product_back", "orange"),
            ("product_side", "yellow"),
            ("model_front", "purple"),
            ("model_back", "pink"),
            ("model_side", "white"),
        ]:
            make_image(self.input_root / f"{view}.png", color)

        self.workflow_file = self.workflow_root / "spring_summer_top.json"
        self.workflow_file.write_text(
            json.dumps(
                {
                    "workflow_id": "spring-summer-top",
                    "supported_subcategories": ["春夏T恤", "马甲"],
                    "views": ["front", "back"],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        self.config = AppConfig(
            general_rules_path=self.rules_dir / "general_rules.md",
            pipeline_rules_path=self.rules_dir / "pipeline_rules.md",
            product_data_path=self.product_csv,
            model_library_path=self.model_root,
            scene_library_path=self.scene_root,
            output_root=self.output_root,
            log_root=self.log_root,
            workflow_template_path=self.workflow_file,
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_rule_loader_parses_markdown_into_structured_rules(self) -> None:
        loader = RuleLoader()

        rules = loader.load(self.config.general_rules_path, self.config.pipeline_rules_path)

        self.assertIsInstance(rules, RuleSet)
        self.assertEqual(rules.naming_pattern, "yyyymmdd-ai模特生成")
        self.assertEqual(rules.retry_limit, 1)
        self.assertIn("春夏T恤", rules.category_rules)
        self.assertEqual(rules.category_rules["春夏T恤"].scene_names, ["阳台绿植", "沙滩度假"])
        self.assertEqual(rules.category_rules["春夏T恤"].light_profiles, ["窗边通透顺光", "柔化正午亮光"])
        self.assertIn("纯棉轻薄透气", rules.category_rules["春夏T恤"].focus)
        self.assertEqual(rules.dog_priority[:3], ["腊肠", "贵宾", "吉娃娃"])
        self.assertIn("德文猫", rules.allowed_cat_breeds)

    def test_product_catalog_reads_matching_product(self) -> None:
        catalog = ProductCatalog()

        product = catalog.get(self.product_csv, "SKU-001")

        self.assertIsInstance(product, ProductRecord)
        self.assertEqual(product.product_name, "海风条纹T恤")
        self.assertEqual(product.subcategory, "春夏T恤")

    def test_product_catalog_can_resolve_product_by_name(self) -> None:
        catalog = ProductCatalog()

        product = catalog.find_by_name(self.product_csv, "海风条纹T恤")

        self.assertEqual(product.product_id, "SKU-001")
        self.assertEqual(product.product_name, "海风条纹T恤")

    def test_product_catalog_allows_variant_rows_for_same_product(self) -> None:
        csv_path = self.root / "variants.csv"
        with csv_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(
                fh,
                fieldnames=["货品编码", "货品名称", "规格名称", "货品分类"],
            )
            writer.writeheader()
            writer.writerow({"货品编码": "330317707", "货品名称": "彩虹流苏小背心", "规格名称": "彩虹/XS", "货品分类": "衣服/2026年秋冬"})
            writer.writerow({"货品编码": "330317707", "货品名称": "彩虹流苏小背心", "规格名称": "彩虹/S", "货品分类": "衣服/2026年秋冬"})

        catalog = ProductCatalog()
        product = catalog.get(csv_path, "330317707")

        self.assertEqual(product.product_name, "彩虹流苏小背心")
        self.assertEqual(product.subcategory, "马甲")

    def test_compliance_rejects_forbidden_species_combo(self) -> None:
        loader = RuleLoader()
        rules = loader.load(self.config.general_rules_path, self.config.pipeline_rules_path)
        catalog = ProductCatalog()
        product = catalog.get(self.product_csv, "SKU-002")
        validator = ComplianceValidator()

        result = validator.validate(
            product=product,
            rules=rules,
            chosen_species="dog",
            chosen_breed="法斗",
            scene_name="童趣室内游乐角",
        )

        self.assertFalse(result.passed)
        self.assertTrue(any("法斗" in reason for reason in result.reasons))

    def test_job_planner_creates_jobs_using_cached_assets(self) -> None:
        loader = RuleLoader()
        rules = loader.load(self.config.general_rules_path, self.config.pipeline_rules_path)
        catalog = ProductCatalog()
        product = catalog.get(self.product_csv, "SKU-001")
        registry = AssetRegistry()
        assets = registry.build_index(self.model_root, self.scene_root, self.input_root)
        planner = JobPlanner()

        jobs = planner.plan(product, rules, assets, self.output_root)

        self.assertEqual(len(jobs), 2)
        self.assertTrue(all(isinstance(job, RenderJob) for job in jobs))
        self.assertEqual(jobs[0].model_breed, "腊肠")
        self.assertEqual(jobs[0].scene_id, "阳台绿植")
        self.assertEqual(len(jobs[0].input_images), 6)
        self.assertEqual(jobs[0].locked_params["rule_light"], "窗边通透顺光")
        self.assertIn("白色花架", jobs[0].locked_params["rule_elements"])

    def test_job_planner_can_map_rule_scene_to_real_scene_asset(self) -> None:
        flat_models = self.root / "real_models"
        flat_scenes = self.root / "real_scenes"
        flat_models.mkdir()
        flat_scenes.mkdir()
        make_image(flat_models / "腊肠犬正面展示图.png", "blue")
        make_image(flat_scenes / "户外街景.jpg", "yellow")
        make_image(flat_scenes / "影棚纯色.jpg", "green")

        registry = AssetRegistry()
        assets = registry.build_index(flat_models, flat_scenes, self.input_root)
        loader = RuleLoader()
        rules = loader.load(self.config.general_rules_path, self.config.pipeline_rules_path)
        product = ProductRecord(
            product_id="330317707",
            product_name="彩虹流苏小背心",
            category="外套系列",
            subcategory="马甲",
            style="潮流叠穿",
        )
        planner = JobPlanner()

        jobs = planner.plan(product, rules, assets, self.output_root)

        self.assertEqual({job.scene_id for job in jobs}, {"户外街景", "影棚纯色"})

    def test_workflow_adapter_writes_rendered_file(self) -> None:
        loader = RuleLoader()
        rules = loader.load(self.config.general_rules_path, self.config.pipeline_rules_path)
        catalog = ProductCatalog()
        product = catalog.get(self.product_csv, "SKU-001")
        registry = AssetRegistry()
        assets = registry.build_index(self.model_root, self.scene_root, self.input_root)
        planner = JobPlanner()
        job = planner.plan(product, rules, assets, self.output_root)[0]
        adapter = WorkflowAdapter()

        result = adapter.run(job, self.workflow_file)

        self.assertEqual(result.status, "success")
        self.assertEqual(len(result.output_files), 1)
        self.assertTrue(result.output_files[0].exists())

    def test_workflow_adapter_builds_comfyui_request_payload(self) -> None:
        loader = RuleLoader()
        rules = loader.load(self.config.general_rules_path, self.config.pipeline_rules_path)
        catalog = ProductCatalog()
        product = catalog.get(self.product_csv, "SKU-001")
        registry = AssetRegistry()
        assets = registry.build_index(self.model_root, self.scene_root, self.input_root)
        planner = JobPlanner()
        job = planner.plan(product, rules, assets, self.output_root)[0]
        comfy_file = self.workflow_root / "comfyui_template.json"
        comfy_file.write_text(
            json.dumps(
                {
                    "workflow_id": "pet-comfy",
                    "engine_mode": "comfyui_http",
                    "endpoint": "http://127.0.0.1:8188/prompt",
                    "prompt_template": {
                        "10": {"inputs": {"product_image": "{{input.product_front}}", "scene_image": "{{scene.background}}"}},
                        "11": {"inputs": {"model_image": "{{model.reference}}", "scene_name": "{{job.scene_id}}"}},
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        adapter = WorkflowAdapter()

        payload = adapter.build_comfyui_payload(job, comfy_file)

        self.assertEqual(payload["client_id"], job.job_id)
        self.assertEqual(payload["prompt"]["10"]["inputs"]["product_image"], str(job.input_images["product_front"]))
        self.assertEqual(payload["prompt"]["11"]["inputs"]["scene_name"], job.scene_id)

    def test_workflow_adapter_replaces_rule_prompt_tokens(self) -> None:
        product = ProductCatalog().get(self.product_csv, "SKU-001")
        rules = RuleLoader().load(self.config.general_rules_path, self.config.pipeline_rules_path)
        assets = AssetRegistry().build_index(self.model_root, self.scene_root, self.input_root)
        job = JobPlanner().plan(product, rules, assets, self.output_root)[0]
        comfy_file = self.workflow_root / "comfyui_template.json"
        comfy_file.write_text(
            json.dumps(
                {
                    "workflow_id": "pet-comfy",
                    "engine_mode": "comfyui_http",
                    "endpoint": "http://127.0.0.1:8188/prompt",
                    "prompt_template": {
                        "6": {
                            "inputs": {
                                "text": "{{job.product_name}} {{job.subcategory}} {{rule.scene}} {{rule.light}} {{rule.elements}} {{rule.style}} {{rule.focus}} {{rule.constraints}}"
                            }
                        }
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        payload = WorkflowAdapter().build_comfyui_payload(job, comfy_file)

        prompt_text = payload["prompt"]["6"]["inputs"]["text"]
        self.assertIn("海风条纹T恤", prompt_text)
        self.assertIn("春夏T恤", prompt_text)
        self.assertIn("阳台绿植", prompt_text)
        self.assertIn("窗边通透顺光", prompt_text)
        self.assertIn("白色花架", prompt_text)

    @patch("pet_image_tool.workflow.time.sleep", return_value=None)
    @patch("pet_image_tool.workflow.request.urlopen")
    def test_workflow_adapter_downloads_comfyui_history_output(self, mock_urlopen, _mock_sleep) -> None:
        loader = RuleLoader()
        rules = loader.load(self.config.general_rules_path, self.config.pipeline_rules_path)
        catalog = ProductCatalog()
        product = catalog.get(self.product_csv, "SKU-001")
        registry = AssetRegistry()
        assets = registry.build_index(self.model_root, self.scene_root, self.input_root)
        planner = JobPlanner()
        job = planner.plan(product, rules, assets, self.output_root)[0]
        comfy_file = self.workflow_root / "comfyui_template.json"
        comfy_file.write_text(
            json.dumps(
                {
                    "workflow_id": "pet-comfy",
                    "engine_mode": "comfyui_http",
                    "endpoint": "http://127.0.0.1:8188/prompt",
                    "history_timeout_seconds": 2,
                    "history_poll_interval_seconds": 0,
                    "prompt_template": {
                        "1": {"class_type": "SaveImage", "inputs": {"images": ["2", 0]}},
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        class _Response:
            def __init__(self, body: bytes):
                self.body = body

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def read(self):
                return self.body

        def fake_urlopen(req, timeout=0):
            url = req.full_url if hasattr(req, "full_url") else str(req)
            if url.endswith("/prompt"):
                return _Response(json.dumps({"prompt_id": "abc-123"}).encode("utf-8"))
            if url.endswith("/history/abc-123"):
                return _Response(
                    json.dumps(
                        {
                            "abc-123": {
                                "outputs": {
                                    "1": {
                                        "images": [
                                            {
                                                "filename": "pet_scene_00001_.png",
                                                "subfolder": "",
                                                "type": "output",
                                            }
                                        ]
                                    }
                                }
                            }
                        }
                    ).encode("utf-8")
                )
            parsed = urlparse(url)
            if parsed.path == "/view":
                query = parse_qs(parsed.query)
                self.assertEqual(query["filename"][0], "pet_scene_00001_.png")
                return _Response(b"\x89PNG\r\n\x1a\nfake")
            raise AssertionError(f"unexpected url {url}")

        mock_urlopen.side_effect = fake_urlopen
        adapter = WorkflowAdapter()

        result = adapter.run(job, comfy_file)

        self.assertEqual(result.status, "success")
        self.assertEqual(result.output_files, [job.output_path])
        self.assertEqual(job.output_path.read_bytes(), b"\x89PNG\r\n\x1a\nfake")

    @patch("pet_image_tool.workflow.time.sleep", return_value=None)
    @patch("pet_image_tool.workflow.request.urlopen")
    def test_workflow_adapter_uploads_local_images_before_prompt(self, mock_urlopen, _mock_sleep) -> None:
        loader = RuleLoader()
        rules = loader.load(self.config.general_rules_path, self.config.pipeline_rules_path)
        product = ProductCatalog().get(self.product_csv, "SKU-001")
        assets = AssetRegistry().build_index(self.model_root, self.scene_root, self.input_root)
        job = JobPlanner().plan(product, rules, assets, self.output_root)[0]
        comfy_file = self.workflow_root / "comfyui_template.json"
        comfy_file.write_text(
            json.dumps(
                {
                    "workflow_id": "pet-comfy",
                    "engine_mode": "comfyui_http",
                    "endpoint": "http://127.0.0.1:8188/prompt",
                    "upload_inputs": True,
                    "history_timeout_seconds": 2,
                    "history_poll_interval_seconds": 0,
                    "prompt_template": {
                        "10": {"class_type": "LoadImage", "inputs": {"image": "{{input.product_front}}"}},
                        "11": {"class_type": "LoadImage", "inputs": {"image": "{{model.reference}}"}},
                        "23": {"class_type": "SaveImage", "inputs": {"images": ["22", 0]}},
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        submitted_prompts: list[dict] = []
        upload_count = 0

        class _Response:
            def __init__(self, body: bytes):
                self.body = body

            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def read(self):
                return self.body

        def fake_urlopen(req, timeout=0):
            nonlocal upload_count
            url = req.full_url if hasattr(req, "full_url") else str(req)
            if url.endswith("/upload/image"):
                upload_count += 1
                return _Response(json.dumps({"name": f"uploaded_{upload_count}.png"}).encode("utf-8"))
            if url.endswith("/prompt"):
                submitted_prompts.append(json.loads(req.data.decode("utf-8"))["prompt"])
                return _Response(json.dumps({"prompt_id": "abc-123"}).encode("utf-8"))
            if url.endswith("/history/abc-123"):
                return _Response(
                    json.dumps(
                        {
                            "abc-123": {
                                "outputs": {
                                    "23": {
                                        "images": [
                                            {"filename": "out.png", "subfolder": "", "type": "output"}
                                        ]
                                    }
                                }
                            }
                        }
                    ).encode("utf-8")
                )
            if urlparse(url).path == "/view":
                return _Response(b"\x89PNG\r\n\x1a\nfake")
            raise AssertionError(f"unexpected url {url}")

        mock_urlopen.side_effect = fake_urlopen

        result = WorkflowAdapter().run(job, comfy_file)

        self.assertEqual(result.status, "success")
        self.assertGreaterEqual(upload_count, 2)
        self.assertEqual(submitted_prompts[0]["10"]["inputs"]["image"], "uploaded_1.png")
        self.assertTrue(submitted_prompts[0]["11"]["inputs"]["image"].startswith("uploaded_"))
        self.assertNotIn(str(self.model_root), submitted_prompts[0]["11"]["inputs"]["image"])

    def test_archive_service_creates_three_level_output_tree(self) -> None:
        archive = ArchiveService()
        target = archive.build_output_path(
            output_root=self.output_root,
            product_name="海风条纹T恤",
            breed_name="腊肠",
            extension=".png",
        )

        self.assertEqual(target.parent.name, "腊肠")
        self.assertEqual(target.parent.parent.name, "海风条纹T恤")
        self.assertRegex(target.name, r"\d{8}-ai模特生成\.png")

    def test_archive_service_generates_unique_names_per_scene(self) -> None:
        archive = ArchiveService()
        target_one = archive.build_output_path(
            output_root=self.output_root,
            product_name="海风条纹T恤",
            breed_name="腊肠",
            extension=".png",
            suffix="户外街景",
        )
        target_two = archive.build_output_path(
            output_root=self.output_root,
            product_name="海风条纹T恤",
            breed_name="腊肠",
            extension=".png",
            suffix="影棚纯色",
        )

        self.assertNotEqual(target_one.name, target_two.name)

    def test_run_manager_retries_once_and_records_logs(self) -> None:
        loader = RuleLoader()
        rules = loader.load(self.config.general_rules_path, self.config.pipeline_rules_path)
        catalog = ProductCatalog()
        product = catalog.get(self.product_csv, "SKU-001")
        registry = AssetRegistry()
        assets = registry.build_index(self.model_root, self.scene_root, self.input_root)
        planner = JobPlanner()
        jobs = planner.plan(product, rules, assets, self.output_root)
        adapter = WorkflowAdapter(fail_once=True)
        manager = RunManager()

        summary = manager.run_batch(jobs, adapter, self.workflow_file, self.log_root)

        self.assertEqual(summary.succeeded, 2)
        self.assertEqual(summary.failed, 0)
        self.assertEqual(adapter.attempts_by_job[jobs[0].job_id], 2)
        self.assertTrue((self.log_root / "runs.sqlite3").exists())

    def test_batch_discovery_finds_complete_product_folders(self) -> None:
        batch_root = self.root / "batch_inputs"
        good = batch_root / "彩虹流苏小背心"
        bad = batch_root / "不完整产品"
        good.mkdir(parents=True)
        bad.mkdir(parents=True)
        for name in ["product_front", "product_back", "product_side", "model_front", "model_back", "model_side"]:
            make_image(good / f"{name}.png", "blue")
        make_image(bad / "product_front.png", "red")

        found = discover_product_inputs(batch_root)

        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].product_name, "彩虹流苏小背心")
        self.assertEqual(found[0].input_root, good)

    def test_pipeline_service_runs_batch_and_collects_per_product_summary(self) -> None:
        batch_root = self.root / "batch_inputs"
        good = batch_root / "海风条纹T恤"
        good.mkdir(parents=True)
        for name in ["product_front", "product_back", "product_side", "model_front", "model_back", "model_side"]:
            make_image(good / f"{name}.png", "blue")

        service = PipelineService()

        summary = service.run_batch(self.config, batch_root)

        self.assertEqual(summary.products_total, 1)
        self.assertEqual(summary.products_succeeded, 1)
        self.assertEqual(summary.products_failed, 0)
        self.assertEqual(summary.item_summaries[0].product_name, "海风条纹T恤")
        self.assertEqual(summary.item_summaries[0].job_summary.succeeded, 2)

    def test_pipeline_service_formats_batch_summary_for_ui(self) -> None:
        batch_root = self.root / "batch_inputs"
        good = batch_root / "海风条纹T恤"
        good.mkdir(parents=True)
        for name in ["product_front", "product_back", "product_side", "model_front", "model_back", "model_side"]:
            make_image(good / f"{name}.png", "blue")

        service = PipelineService()
        summary = service.run_batch(self.config, batch_root)

        text = service.format_batch_summary(summary)

        self.assertIn("批量完成", text)
        self.assertIn("海风条纹T恤", text)

    def test_prepare_product_folder_standardizes_six_raw_images(self) -> None:
        raw_root = self.root / "raw"
        output_root = self.root / "prepared"
        product_dir = raw_root / "彩虹流苏小背心"
        product_dir.mkdir(parents=True)
        for name, color in [
            ("PIC_9454.JPG", "red"),
            ("PIC_9455.JPG", "orange"),
            ("PIC_9457.JPG", "yellow"),
            ("PIC_9509.JPG", "green"),
            ("PIC_9511.JPG", "blue"),
            ("PIC_9513.JPG", "purple"),
        ]:
            make_image(product_dir / name, color)

        bundle = prepare_product_folder(
            product_dir,
            output_root,
            classifier=StubBundleClassifier(
                {
                    "PIC_9454.JPG": ("product", "front", 0.91),
                    "PIC_9455.JPG": ("product", "side", 0.92),
                    "PIC_9457.JPG": ("product", "back", 0.93),
                    "PIC_9509.JPG": ("model", "back", 0.94),
                    "PIC_9511.JPG": ("model", "side", 0.95),
                    "PIC_9513.JPG": ("model", "front", 0.96),
                }
            ),
        )

        self.assertIsInstance(bundle, PreparedInputBundle)
        self.assertEqual(bundle.product_name, "彩虹流苏小背心")
        self.assertTrue((bundle.input_root / "product_front.png").exists())
        self.assertTrue((bundle.input_root / "product_back.png").exists())
        self.assertTrue((bundle.input_root / "product_side.png").exists())
        self.assertTrue((bundle.input_root / "model_front.png").exists())
        self.assertTrue((bundle.input_root / "model_back.png").exists())
        self.assertTrue((bundle.input_root / "model_side.png").exists())

    def test_prepare_product_folder_maps_named_product_and_model_views(self) -> None:
        raw_root = self.root / "raw_named"
        output_root = self.root / "prepared_named"
        product_dir = raw_root / "彩虹流苏小背心"
        product_dir.mkdir(parents=True)
        source_colors = {
            "架子正背.png": "red",
            "架子背侧.png": "orange",
            "架子胸前.png": "yellow",
            "模特正面.png": "green",
            "模特侧面.png": "blue",
            "模特侧背.png": "purple",
        }
        for name, color in source_colors.items():
            make_image(product_dir / name, color)

        bundle = prepare_product_folder(
            product_dir,
            output_root,
            classifier=StubBundleClassifier(
                {
                    "架子正背.png": ("product", "front", 0.96),
                    "架子背侧.png": ("product", "side", 0.95),
                    "架子胸前.png": ("product", "back", 0.94),
                    "模特正面.png": ("model", "front", 0.97),
                    "模特侧面.png": ("model", "side", 0.93),
                    "模特侧背.png": ("model", "back", 0.92),
                }
            ),
        )

        self.assertEqual(Image.open(bundle.input_root / "product_front.png").getpixel((0, 0)), (255, 0, 0))
        self.assertEqual(Image.open(bundle.input_root / "product_side.png").getpixel((0, 0)), (255, 165, 0))
        self.assertEqual(Image.open(bundle.input_root / "product_back.png").getpixel((0, 0)), (255, 255, 0))
        self.assertEqual(Image.open(bundle.input_root / "model_front.png").getpixel((0, 0)), (0, 128, 0))
        self.assertEqual(Image.open(bundle.input_root / "model_side.png").getpixel((0, 0)), (0, 0, 255))
        self.assertEqual(Image.open(bundle.input_root / "model_back.png").getpixel((0, 0)), (128, 0, 128))

    def test_prepare_product_folder_uses_visual_view_mapping_over_filename(self) -> None:
        raw_root = self.root / "raw_visual"
        output_root = self.root / "prepared_visual"
        product_dir = raw_root / "彩虹流苏小背心"
        product_dir.mkdir(parents=True)
        source_colors = {
            "x1.png": "red",
            "x2.png": "orange",
            "x3.png": "yellow",
            "x4.png": "green",
            "x5.png": "blue",
            "x6.png": "purple",
        }
        for name, color in source_colors.items():
            make_image(product_dir / name, color)

        bundle = prepare_product_folder(
            product_dir,
            output_root,
            classifier=StubBundleClassifier(
                {
                    "x1.png": ("product", "side", 0.93),
                    "x2.png": ("product", "back", 0.95),
                    "x3.png": ("product", "front", 0.96),
                    "x4.png": ("model", "back", 0.91),
                    "x5.png": ("model", "front", 0.97),
                    "x6.png": ("model", "side", 0.94),
                }
            ),
        )

        self.assertEqual(Image.open(bundle.input_root / "product_front.png").getpixel((0, 0)), (255, 255, 0))
        self.assertEqual(Image.open(bundle.input_root / "product_side.png").getpixel((0, 0)), (255, 0, 0))
        self.assertEqual(Image.open(bundle.input_root / "product_back.png").getpixel((0, 0)), (255, 165, 0))
        self.assertEqual(Image.open(bundle.input_root / "model_front.png").getpixel((0, 0)), (0, 0, 255))
        self.assertEqual(Image.open(bundle.input_root / "model_side.png").getpixel((0, 0)), (128, 0, 128))
        self.assertEqual(Image.open(bundle.input_root / "model_back.png").getpixel((0, 0)), (0, 128, 0))
        self.assertTrue((bundle.input_root / "view_report.json").exists())

    def test_prepare_product_folder_rejects_duplicate_visual_views(self) -> None:
        raw_root = self.root / "raw_duplicate_visual"
        output_root = self.root / "prepared_duplicate_visual"
        product_dir = raw_root / "彩虹流苏小背心"
        product_dir.mkdir(parents=True)
        for name, color in [
            ("a.png", "red"),
            ("b.png", "orange"),
            ("c.png", "yellow"),
            ("d.png", "green"),
            ("e.png", "blue"),
            ("f.png", "purple"),
        ]:
            make_image(product_dir / name, color)

        with self.assertRaisesRegex(ValueError, "视角"):
            prepare_product_folder(
                product_dir,
                output_root,
                classifier=StubBundleClassifier(
                    {
                        "a.png": ("product", "front", 0.92),
                        "b.png": ("product", "front", 0.91),
                        "c.png": ("product", "back", 0.90),
                        "d.png": ("model", "front", 0.95),
                        "e.png": ("model", "side", 0.94),
                        "f.png": ("model", "back", 0.93),
                    }
                ),
            )

    def test_bootstrap_workspace_creates_missing_operational_dirs(self) -> None:
        project_root = self.root / "project"
        project_root.mkdir()
        config_path = project_root / "config" / "app.yaml"
        config_path.parent.mkdir(parents=True)
        config_path.write_text(
            json.dumps(
                {
                    "general_rules_path": str(self.rules_dir / "general_rules.md"),
                    "pipeline_rules_path": str(self.rules_dir / "pipeline_rules.md"),
                    "product_data_path": str(self.product_csv),
                    "model_library_path": str(self.model_root),
                    "scene_library_path": str(self.scene_root),
                    "output_root": str(project_root / "outputs"),
                    "log_root": str(project_root / "logs"),
                    "workflow_template_path": str(project_root / "workflows" / "spring_summer_top.json"),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        result = bootstrap_workspace(project_root, config_path)

        self.assertTrue((project_root / "prepared_inputs").exists())
        self.assertTrue((project_root / "batch_inputs_raw").exists())
        self.assertTrue((project_root / "batch_inputs_ready").exists())
        self.assertTrue((project_root / "logs").exists())
        self.assertTrue((project_root / "outputs").exists())
        self.assertTrue((project_root / "workflows" / "spring_summer_top.json").exists())
        self.assertIn("prepared_inputs", [path.name for path in result.created_paths])

    def test_build_starter_comfyui_template_contains_required_placeholders(self) -> None:
        template = build_starter_comfyui_template()

        self.assertEqual(template["engine_mode"], "comfyui_http")
        template_text = json.dumps(template, ensure_ascii=False)
        self.assertEqual(template["prompt_template"]["20"]["class_type"], "VAEEncode")
        self.assertEqual(template["prompt_template"]["20"]["inputs"]["pixels"], ["11", 0])
        for token in [
            "{{input.product_front}}",
            "{{model.reference}}",
            "{{scene.background}}",
            "{{job.scene_id}}",
            "{{job.product_name}}",
            "{{rule.light}}",
            "{{rule.elements}}",
            "{{rule.focus}}",
        ]:
            self.assertIn(token, template_text)

    def test_bootstrap_workspace_creates_starter_comfyui_template(self) -> None:
        project_root = self.root / "project_with_starter"
        project_root.mkdir()
        config_path = project_root / "config" / "app.yaml"
        config_path.parent.mkdir(parents=True)
        starter_path = project_root / "workflows" / "comfyui_starter_pet_scene.json"
        config_path.write_text(
            json.dumps(
                {
                    "general_rules_path": str(self.rules_dir / "general_rules.md"),
                    "pipeline_rules_path": str(self.rules_dir / "pipeline_rules.md"),
                    "product_data_path": str(self.product_csv),
                    "model_library_path": str(self.model_root),
                    "scene_library_path": str(self.scene_root),
                    "output_root": str(project_root / "outputs"),
                    "log_root": str(project_root / "logs"),
                    "workflow_template_path": str(project_root / "workflows" / "spring_summer_top.json"),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        bootstrap_workspace(project_root, config_path)

        self.assertTrue(starter_path.exists())

    @patch("pet_image_tool.comfyui.request.urlopen")
    def test_check_comfyui_endpoint_reports_healthy_server(self, mock_urlopen) -> None:
        class _Response:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def read(self):
                return b'{"status":"ok"}'

        mock_urlopen.return_value = _Response()

        result = check_comfyui_endpoint("http://127.0.0.1:8188")

        self.assertIsInstance(result, ComfyUIHealth)
        self.assertTrue(result.ok)
        self.assertIn("127.0.0.1:8188", result.endpoint)

    def test_switch_workflow_template_updates_config_to_starter(self) -> None:
        config_path = self.root / "config.json"
        starter_path = self.root / "workflows" / "comfyui_starter_pet_scene.json"
        starter_path.parent.mkdir(parents=True, exist_ok=True)
        starter_path.write_text(json.dumps(build_starter_comfyui_template(), ensure_ascii=False), encoding="utf-8")
        config_path.write_text(
            json.dumps(
                {
                    "general_rules_path": str(self.rules_dir / "general_rules.md"),
                    "pipeline_rules_path": str(self.rules_dir / "pipeline_rules.md"),
                    "product_data_path": str(self.product_csv),
                    "model_library_path": str(self.model_root),
                    "scene_library_path": str(self.scene_root),
                    "output_root": str(self.output_root),
                    "log_root": str(self.log_root),
                    "workflow_template_path": str(self.workflow_file),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )

        switch_workflow_template(config_path, starter_path)
        payload = json.loads(config_path.read_text(encoding="utf-8"))

        self.assertEqual(payload["workflow_template_path"], str(starter_path))

    @patch("pet_image_tool.comfyui.request.urlopen")
    def test_list_comfyui_checkpoints_reads_object_info(self, mock_urlopen) -> None:
        class _Response:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def read(self):
                return json.dumps(
                    {
                        "CheckpointLoaderSimple": {
                            "input": {
                                "required": {
                                    "ckpt_name": [["pet-model.safetensors", "base.ckpt"], {"tooltip": "checkpoint"}]
                                }
                            }
                        }
                    }
                ).encode("utf-8")

        mock_urlopen.return_value = _Response()

        result = list_comfyui_checkpoints("http://127.0.0.1:8188")

        self.assertTrue(result.ok)
        self.assertEqual(result.checkpoints, ["pet-model.safetensors", "base.ckpt"])

    @patch("pet_image_tool.comfyui.request.urlopen")
    def test_list_comfyui_checkpoints_reports_missing_models(self, mock_urlopen) -> None:
        class _Response:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def read(self):
                return json.dumps(
                    {
                        "CheckpointLoaderSimple": {
                            "input": {
                                "required": {
                                    "ckpt_name": [[], {"tooltip": "checkpoint"}]
                                }
                            }
                        }
                    }
                ).encode("utf-8")

        mock_urlopen.return_value = _Response()

        result = list_comfyui_checkpoints("http://127.0.0.1:8188")

        self.assertFalse(result.ok)
        self.assertEqual(result.checkpoints, [])
        self.assertIn("No ComfyUI checkpoints", result.message)

    def test_asset_registry_supports_flat_real_world_model_and_scene_dirs(self) -> None:
        flat_models = self.root / "flat_models"
        flat_scenes = self.root / "flat_scenes"
        flat_models.mkdir()
        flat_scenes.mkdir()
        make_image(flat_models / "腊肠犬正面展示图.png", "blue")
        make_image(flat_models / "腊肠犬背面展示图.png", "red")
        make_image(flat_models / "腊肠犬侧面展示图.png", "green")
        make_image(flat_scenes / "户外街景.jpg", "yellow")

        registry = AssetRegistry()
        assets = registry.build_index(flat_models, flat_scenes, self.input_root)

        self.assertIn("腊肠", assets.models_by_breed)
        self.assertIn("户外街景", assets.scenes_by_name)


if __name__ == "__main__":
    unittest.main()
