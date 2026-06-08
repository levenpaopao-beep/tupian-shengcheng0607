from __future__ import annotations

import csv
import base64
import json
import os
import shutil
import sqlite3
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
from pet_image_tool.config import load_config
from pet_image_tool.prepare import PreparedInputBundle, prepare_product_folder
from pet_image_tool.workflow_scaffold import build_starter_comfyui_template
from pet_image_tool.archive import ArchiveService
from pet_image_tool.asset_registry import AssetRegistry
from pet_image_tool.compliance import ComplianceValidator
from pet_image_tool.models import AppConfig, ProductRecord, RenderJob, RenderResult, RenderSelection, RuleSet
from pet_image_tool.planner import JobPlanner
from pet_image_tool.product_catalog import ProductCatalog
from pet_image_tool.rule_loader import RuleLoader
from pet_image_tool.run_manager import RunManager
from pet_image_tool.model_presets import ModelPresetStore
from pet_image_tool.scene_presets import ScenePresetStore
from pet_image_tool.service import PipelineService
from pet_image_tool.workflow import WorkflowAdapter
from pet_image_tool.workflow_requirements import production_requirement_issues


def make_image(path: Path, color: str) -> None:
    Image.new("RGB", (32, 32), color=color).save(path)


class StubBundleClassifier:
    def __init__(self, mapping: dict[str, tuple[str, str, float]]) -> None:
        self.mapping = mapping

    def classify_bundle(self, images):
        by_name = {path.name: path for path in images}
        subjects = {}
        for name, (subject, view, score) in self.mapping.items():
            if name not in by_name:
                continue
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

    def test_product_catalog_maps_base_layer_shirts_to_spring_tshirt_rules(self) -> None:
        csv_path = self.root / "base_layers.csv"
        with csv_path.open("w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(
                fh,
                fieldnames=["货品编码", "货品名称", "规格名称", "货品分类"],
            )
            writer.writeheader()
            writer.writerow({"货品编码": "BL-001", "货品名称": "豹纹打底衫-粉", "规格名称": "粉/S", "货品分类": "衣服/上衣"})

        product = ProductCatalog().get(csv_path, "BL-001")

        self.assertEqual(product.category, "春夏休闲上衣")
        self.assertEqual(product.subcategory, "春夏T恤")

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

    def test_load_config_falls_back_to_copy_markdown_paths(self) -> None:
        config_path = self.root / "config" / "app.yaml"
        config_path.parent.mkdir()
        general_copy = self.root / "出图场景和模特定义_副本.md"
        pipeline_copy = self.root / "宠物服装电商图文AI自动化出图优化需求文档_副本.md"
        anchor_copy = self.root / "正反面锚定标准_副本.md"
        for path in [general_copy, pipeline_copy, anchor_copy]:
            path.write_text("规则内容", encoding="utf-8")
        config_path.write_text(
            json.dumps(
                {
                    "general_rules_path": str(self.root / "出图场景和模特定义.md"),
                    "pipeline_rules_path": str(self.root / "宠物服装电商图文AI自动化出图优化需求文档.md"),
                    "product_data_path": str(self.product_csv),
                    "model_library_path": str(self.model_root),
                    "scene_library_path": str(self.scene_root),
                    "output_root": str(self.output_root),
                    "log_root": str(self.log_root),
                    "workflow_template_path": str(self.workflow_file),
                    "anchor_rules_path": str(self.root / "正反面锚定标准.md"),
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        config = load_config(config_path)

        self.assertEqual(config.general_rules_path, general_copy)
        self.assertEqual(config.pipeline_rules_path, pipeline_copy)
        self.assertEqual(config.anchor_rules_path, anchor_copy)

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

    def test_asset_registry_loads_model_and_scene_prompt_libraries(self) -> None:
        (self.model_root / "模特风格解析库.json").write_text(
            json.dumps(
                {
                    "models": {
                        "dachshund-main": {
                            "positive_prompt": "固定腊肠犬模特，长身体短腿，毛色稳定",
                            "style_constraints": "保持五官、体型、毛发特征不变",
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
                        "阳台绿植": {
                            "positive_prompt": "明亮阳台绿植场景，白色花架，多层绿植",
                            "style_constraints": "窗边通透顺光，干净电商构图",
                        }
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        assets = AssetRegistry().build_index(self.model_root, self.scene_root, self.input_root)

        model = assets.models_by_breed["腊肠"][0]
        scene = assets.scenes_by_name["阳台绿植"]
        self.assertIn("固定腊肠犬模特", model.prompt)
        self.assertIn("毛发特征不变", model.style_constraints)
        self.assertIn("明亮阳台绿植场景", scene.prompt)
        self.assertIn("干净电商构图", scene.style_constraints)

    def test_scene_preset_store_creates_thumbnail_prompt_and_deletes_scene(self) -> None:
        source = self.root / "custom-scene.png"
        make_image(source, "green")

        preset = ScenePresetStore().create_from_reference(
            self.scene_root,
            scene_name="新中式客厅",
            category="室内",
            note="浅木地板、米白墙面、柔和窗光",
            image_paths=[source],
            default_model_breed="贵宾",
        )

        self.assertIn("主体出现在该场景中", preset.positive_prompt)
        self.assertNotIn("宠物", preset.positive_prompt)
        self.assertTrue((self.scene_root / "新中式客厅" / "thumbnail.png").exists())
        assets = AssetRegistry().build_index(self.model_root, self.scene_root, self.input_root)
        self.assertIn("新中式客厅", assets.scenes_by_name)

        deleted = ScenePresetStore().delete(self.scene_root, "新中式客厅")

        self.assertTrue(deleted)
        self.assertFalse((self.scene_root / "新中式客厅").exists())

    def test_model_preset_store_creates_thumbnail_prompt_and_deletes_model(self) -> None:
        source = self.root / "custom-model.png"
        make_image(source, "blue")

        preset = ModelPresetStore().save(
            self.model_root,
            model_name="奶油贵宾固定模特",
            species="dog",
            breed="贵宾",
            note="奶油色卷毛，正面五官清晰",
            reference_image=source,
        )

        self.assertIn("固定狗狗模特", preset.positive_prompt)
        self.assertTrue((self.model_root / "dog" / "贵宾" / "奶油贵宾固定模特" / "thumbnail.png").exists())
        assets = AssetRegistry().build_index(self.model_root, self.scene_root, self.input_root)
        self.assertTrue(any(asset.model_id == "奶油贵宾固定模特" for asset in assets.models_by_breed["贵宾"]))

        deleted = ModelPresetStore().delete(self.model_root, "奶油贵宾固定模特")

        self.assertTrue(deleted)
        self.assertFalse((self.model_root / "dog" / "贵宾" / "奶油贵宾固定模特").exists())

    def test_service_creates_model_preset_with_three_views_and_syncs_prompt_library(self) -> None:
        front = self.root / "front.png"
        back = self.root / "back.png"
        side = self.root / "side.png"
        make_image(front, "blue")
        make_image(back, "red")
        make_image(side, "green")

        preset = PipelineService().create_model_preset(
            self.config,
            model_name="三视图贵宾",
            species="dog",
            breed="贵宾",
            note="奶油色卷毛，三视图完整",
            reference_image=front,
            back_image=back,
            side_image=side,
        )

        manifest = json.loads((preset.root / "manifest.json").read_text(encoding="utf-8"))
        prompt_library = json.loads((self.model_root / "模特风格解析库.json").read_text(encoding="utf-8"))
        self.assertTrue((preset.root / "reference.png").exists())
        self.assertTrue((preset.root / "back.png").exists())
        self.assertTrue((preset.root / "side.png").exists())
        self.assertEqual(manifest["view_images"]["front"], "reference.png")
        self.assertEqual(manifest["view_images"]["back"], "back.png")
        self.assertEqual(manifest["view_images"]["side"], "side.png")
        self.assertIn("三视图贵宾", prompt_library["models"])

    def test_service_deletes_scene_preset_from_active_library_and_prompt_library(self) -> None:
        source = self.root / "custom-scene.png"
        make_image(source, "green")
        service = PipelineService()
        service.create_scene_preset(
            self.config,
            scene_name="浅木客厅",
            category="室内",
            note="浅木地板、柔和窗光",
            image_paths=[source],
        )

        deleted = service.delete_scene_preset(self.config, "浅木客厅")
        prompt_library = json.loads((self.scene_root / "场景风格解析库.json").read_text(encoding="utf-8"))

        self.assertTrue(deleted)
        self.assertFalse((self.scene_root / "浅木客厅").exists())
        self.assertTrue((self.scene_root / "_deleted_assets" / "浅木客厅").exists())
        self.assertNotIn("浅木客厅", prompt_library["scenes"])

    def test_job_planner_attaches_asset_prompts_to_locked_params(self) -> None:
        (self.model_root / "模特风格解析库.json").write_text(
            json.dumps({"models": {"dachshund-main": {"positive_prompt": "固定腊肠犬模特"}}}, ensure_ascii=False),
            encoding="utf-8",
        )
        (self.scene_root / "场景风格解析库.json").write_text(
            json.dumps({"scenes": {"阳台绿植": {"positive_prompt": "明亮阳台绿植场景"}}}, ensure_ascii=False),
            encoding="utf-8",
        )
        rules = RuleLoader().load(self.config.general_rules_path, self.config.pipeline_rules_path)
        product = ProductCatalog().get(self.product_csv, "SKU-001")
        assets = AssetRegistry().build_index(self.model_root, self.scene_root, self.input_root)

        job = JobPlanner().plan(product, rules, assets, self.output_root)[0]

        self.assertEqual(job.locked_params["model_prompt"], "固定腊肠犬模特")
        self.assertEqual(job.locked_params["scene_prompt"], "明亮阳台绿植场景")

    def test_job_planner_honors_manual_model_and_scene_selection(self) -> None:
        loader = RuleLoader()
        rules = loader.load(self.config.general_rules_path, self.config.pipeline_rules_path)
        catalog = ProductCatalog()
        product = catalog.get(self.product_csv, "SKU-001")
        registry = AssetRegistry()
        assets = registry.build_index(self.model_root, self.scene_root, self.input_root)
        planner = JobPlanner()

        jobs = planner.plan(
            product,
            rules,
            assets,
            self.output_root,
            selection=RenderSelection(model_breed="贵宾", scene_names=["沙滩度假"]),
        )

        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].model_breed, "贵宾")
        self.assertEqual(jobs[0].scene_id, "沙滩度假")
        self.assertEqual(jobs[0].locked_params["selection_mode"], "manual")

    def test_job_planner_rejects_manual_selection_that_violates_rules(self) -> None:
        scene_dir = self.scene_root / "童趣室内游乐角"
        scene_dir.mkdir()
        (scene_dir / "manifest.json").write_text(
            json.dumps({"scene_id": "童趣室内游乐角", "label": "童趣室内游乐角"}, ensure_ascii=False),
            encoding="utf-8",
        )
        make_image(scene_dir / "background.png", "green")
        loader = RuleLoader()
        rules = loader.load(self.config.general_rules_path, self.config.pipeline_rules_path)
        catalog = ProductCatalog()
        product = catalog.get(self.product_csv, "SKU-002")
        registry = AssetRegistry()
        assets = registry.build_index(self.model_root, self.scene_root, self.input_root)
        planner = JobPlanner()

        with self.assertRaisesRegex(ValueError, "法斗|No available model"):
            planner.plan(
                product,
                rules,
                assets,
                self.output_root,
                selection=RenderSelection(model_breed="法斗", scene_names=["童趣室内游乐角"]),
            )

    def test_job_planner_rejects_manual_scene_missing_from_asset_library(self) -> None:
        loader = RuleLoader()
        rules = loader.load(self.config.general_rules_path, self.config.pipeline_rules_path)
        catalog = ProductCatalog()
        product = catalog.get(self.product_csv, "SKU-001")
        registry = AssetRegistry()
        assets = registry.build_index(self.model_root, self.scene_root, self.input_root)
        del assets.scenes_by_name["阳台绿植"]
        planner = JobPlanner()

        with self.assertRaisesRegex(ValueError, "Manual scene asset missing"):
            planner.plan(
                product,
                rules,
                assets,
                self.output_root,
                selection=RenderSelection(model_breed="贵宾", scene_names=["阳台绿植"]),
            )

    def test_job_planner_allows_manual_scene_asset_outside_default_rule_scenes(self) -> None:
        extra_scene = self.scene_root / "影棚纯色"
        extra_scene.mkdir()
        (extra_scene / "manifest.json").write_text(
            json.dumps({"scene_id": "影棚纯色", "label": "影棚纯色"}, ensure_ascii=False),
            encoding="utf-8",
        )
        make_image(extra_scene / "background.png", "green")
        rules = RuleLoader().load(self.config.general_rules_path, self.config.pipeline_rules_path)
        product = ProductCatalog().get(self.product_csv, "SKU-001")
        assets = AssetRegistry().build_index(self.model_root, self.scene_root, self.input_root)

        jobs = JobPlanner().plan(
            product,
            rules,
            assets,
            self.output_root,
            selection=RenderSelection(model_breed="贵宾", scene_names=["影棚纯色"]),
        )

        self.assertEqual({job.scene_id for job in jobs}, {"影棚纯色"})
        self.assertEqual({job.model_breed for job in jobs}, {"贵宾"})

    def test_job_planner_resolves_manual_scene_dash_variant_alias(self) -> None:
        scene_dir = self.scene_root / "室内衣帽间#2"
        scene_dir.mkdir()
        (scene_dir / "manifest.json").write_text(
            json.dumps({"scene_id": "室内衣帽间#2", "label": "室内衣帽间变体"}, ensure_ascii=False),
            encoding="utf-8",
        )
        make_image(scene_dir / "background.png", "green")
        rules = RuleLoader().load(self.config.general_rules_path, self.config.pipeline_rules_path)
        product = ProductCatalog().get(self.product_csv, "SKU-001")
        assets = AssetRegistry().build_index(self.model_root, self.scene_root, self.input_root)

        jobs = JobPlanner().plan(
            product,
            rules,
            assets,
            self.output_root,
            selection=RenderSelection(model_breed="贵宾", scene_names=["室内衣帽间-2"], allow_scene_aliases=True),
        )

        self.assertEqual({job.scene_id for job in jobs}, {"室内衣帽间#2"})

    def test_job_planner_normalizes_manual_model_breed_alias(self) -> None:
        rules = RuleLoader().load(self.config.general_rules_path, self.config.pipeline_rules_path)
        product = ProductCatalog().get(self.product_csv, "SKU-001")
        assets = AssetRegistry().build_index(self.model_root, self.scene_root, self.input_root)

        jobs = JobPlanner().plan(
            product,
            rules,
            assets,
            self.output_root,
            selection=RenderSelection(model_breed="腊肠犬", scene_names=["阳台绿植"], allow_scene_aliases=True),
        )

        self.assertEqual({job.model_breed for job in jobs}, {"腊肠"})

    def test_pipeline_service_passes_manual_selection_to_planner(self) -> None:
        service = PipelineService()

        jobs = service.plan_jobs(
            self.config,
            self.input_root,
            "SKU-001",
            selection=RenderSelection(model_breed="贵宾", scene_names=["沙滩度假"]),
        )

        self.assertEqual({job.view for job in jobs}, {"front", "back"})
        self.assertTrue(all(job.model_breed == "贵宾" for job in jobs))
        self.assertTrue(all(job.scene_id == "沙滩度假" for job in jobs))

    def test_pipeline_service_creates_jobs_for_workflow_views(self) -> None:
        service = PipelineService()

        jobs = service.plan_jobs(self.config, self.input_root, "SKU-001")

        self.assertEqual(len(jobs), 4)
        self.assertEqual({job.view for job in jobs}, {"front", "back"})
        self.assertTrue(any("front" in job.output_path.stem for job in jobs))
        self.assertTrue(any("back" in job.output_path.stem for job in jobs))

    def test_planner_uses_selected_model_library_view_reference(self) -> None:
        model_manifest = self.model_root / "dog" / "腊肠" / "dachshund-main" / "manifest.json"
        payload = json.loads(model_manifest.read_text(encoding="utf-8"))
        payload["view_images"] = {"front": "reference.png", "back": "back.png"}
        model_manifest.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        make_image(model_manifest.parent / "back.png", "black")

        service = PipelineService()
        jobs = service.plan_jobs(
            self.config,
            self.input_root,
            "SKU-001",
            selection=RenderSelection(model_breed="腊肠", scene_names=["阳台绿植"]),
        )
        back_job = next(job for job in jobs if job.view == "back")

        self.assertEqual(back_job.locked_params["model_view_reference"], str(model_manifest.parent / "back.png"))
        self.assertNotEqual(back_job.locked_params["model_view_reference"], str(self.input_root / "model_back.png"))

    def test_pipeline_service_attaches_prompt_templates_to_jobs(self) -> None:
        prompt_path = self.rules_dir / "全局Prompt模板.md"
        anchor_path = self.rules_dir / "正反面锚定标准.md"
        prompt_path.write_text(
            "# 全局 Prompt 模板\n\n## 1. 正向基础模板\n\n产品一致性正向模板\n\n## 6. 全局负面 Prompt\n\n禁止正反面颠倒",
            encoding="utf-8",
        )
        anchor_path.write_text("# 正反面锚定标准\n\n正面锚定规则\n\n背面锚定规则", encoding="utf-8")
        config = AppConfig(
            general_rules_path=self.config.general_rules_path,
            pipeline_rules_path=self.config.pipeline_rules_path,
            product_data_path=self.config.product_data_path,
            model_library_path=self.config.model_library_path,
            scene_library_path=self.config.scene_library_path,
            output_root=self.config.output_root,
            log_root=self.config.log_root,
            workflow_template_path=self.config.workflow_template_path,
            prompt_template_path=prompt_path,
            anchor_rules_path=anchor_path,
        )

        jobs = PipelineService().plan_jobs(config, self.input_root, "SKU-001")

        self.assertIn("产品一致性正向模板", jobs[0].locked_params["prompt_positive"])
        self.assertIn("禁止正反面颠倒", jobs[0].locked_params["prompt_negative"])
        self.assertIn("正面锚定规则", jobs[0].locked_params["anchor_rules"])

    def test_pipeline_service_attaches_view_specific_anchor_rules(self) -> None:
        prompt_path = self.rules_dir / "全局Prompt模板.md"
        anchor_path = self.rules_dir / "正反面锚定标准.md"
        prompt_path.write_text("正向模板\n\n## 6. 全局负面 Prompt\n\n负面模板", encoding="utf-8")
        anchor_path.write_text(
            "\n".join(
                [
                    "# 正反面锚定标准",
                    "## 1. 总原则",
                    "保留产品结构",
                    "## 1.1 模特朝向与产品服装面映射",
                    "front -> product_back",
                    "## 2. 正面锚定规则",
                    "正面专属锚定",
                    "## 3. 背面锚定规则",
                    "背面专属锚定",
                    "## 4. 侧面锚定规则",
                    "侧面专属锚定",
                    "## 6. 全局负面约束",
                    "禁止正反面颠倒",
                ]
            ),
            encoding="utf-8",
        )
        config = AppConfig(
            general_rules_path=self.config.general_rules_path,
            pipeline_rules_path=self.config.pipeline_rules_path,
            product_data_path=self.config.product_data_path,
            model_library_path=self.config.model_library_path,
            scene_library_path=self.config.scene_library_path,
            output_root=self.config.output_root,
            log_root=self.config.log_root,
            workflow_template_path=self.config.workflow_template_path,
            prompt_template_path=prompt_path,
            anchor_rules_path=anchor_path,
        )

        jobs = PipelineService().plan_jobs(config, self.input_root, "SKU-001")

        anchor_rules = jobs[0].locked_params["anchor_rules"]
        self.assertIn("保留产品结构", anchor_rules)
        self.assertIn("front -> product_back", anchor_rules)
        self.assertIn("正面专属锚定", anchor_rules)
        self.assertIn("禁止正反面颠倒", anchor_rules)
        self.assertNotIn("背面专属锚定", anchor_rules)
        self.assertNotIn("侧面专属锚定", anchor_rules)

    def test_ui_builds_manual_selection_from_plain_values(self) -> None:
        from pet_image_tool.ui import build_render_selection

        selection = build_render_selection("贵宾", "沙滩度假, 阳台绿植")

        self.assertIsNotNone(selection)
        self.assertEqual(selection.model_breed, "贵宾")
        self.assertEqual(selection.scene_names, ["沙滩度假", "阳台绿植"])

    def test_cli_builds_manual_selection_from_arguments(self) -> None:
        from pet_image_tool.__main__ import build_cli_selection

        selection = build_cli_selection("贵宾", ["沙滩度假", "阳台绿植"])

        self.assertIsNotNone(selection)
        self.assertEqual(selection.model_breed, "贵宾")
        self.assertEqual(selection.scene_names, ["沙滩度假", "阳台绿植"])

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

    def test_pipeline_service_run_can_limit_jobs_for_smoke_generation(self) -> None:
        summary = PipelineService().run(self.config, self.input_root, "SKU-001", max_jobs=1)

        self.assertEqual(summary.total, 1)
        self.assertEqual(summary.succeeded, 1)

    def test_pipeline_service_preflight_can_limit_jobs_for_smoke_generation(self) -> None:
        report = PipelineService().preflight(self.config, self.input_root, "SKU-001", max_jobs=1)

        self.assertEqual(report.job_count, 1)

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

    def test_workflow_adapter_replaces_global_prompt_tokens(self) -> None:
        product = ProductCatalog().get(self.product_csv, "SKU-001")
        rules = RuleLoader().load(self.config.general_rules_path, self.config.pipeline_rules_path)
        assets = AssetRegistry().build_index(self.model_root, self.scene_root, self.input_root)
        job = JobPlanner().plan(product, rules, assets, self.output_root)[0]
        job.locked_params["prompt_positive"] = "产品一致性正向模板"
        job.locked_params["prompt_negative"] = "禁止正反面颠倒"
        job.locked_params["anchor_rules"] = "正面锚定规则"
        comfy_file = self.workflow_root / "comfyui_template.json"
        comfy_file.write_text(
            json.dumps(
                {
                    "workflow_id": "pet-comfy",
                    "engine_mode": "comfyui_http",
                    "endpoint": "http://127.0.0.1:8188/prompt",
                    "prompt_template": {
                        "6": {"inputs": {"text": "{{prompt.positive}} {{anchor.rules}}"}},
                        "7": {"inputs": {"text": "{{prompt.negative}}"}},
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        payload = WorkflowAdapter().build_comfyui_payload(job, comfy_file)

        self.assertEqual(payload["prompt"]["6"]["inputs"]["text"], "产品一致性正向模板 正面锚定规则")
        self.assertEqual(payload["prompt"]["7"]["inputs"]["text"], "禁止正反面颠倒")

    def test_workflow_adapter_replaces_asset_prompt_tokens(self) -> None:
        product = ProductCatalog().get(self.product_csv, "SKU-001")
        rules = RuleLoader().load(self.config.general_rules_path, self.config.pipeline_rules_path)
        assets = AssetRegistry().build_index(self.model_root, self.scene_root, self.input_root)
        job = JobPlanner().plan(product, rules, assets, self.output_root)[0]
        job.locked_params["model_prompt"] = "固定腊肠犬模特"
        job.locked_params["model_style_constraints"] = "保持毛色稳定"
        job.locked_params["scene_prompt"] = "明亮阳台绿植场景"
        job.locked_params["scene_style_constraints"] = "窗边通透顺光"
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
                                "text": "{{model.prompt}} {{model.constraints}} {{scene.prompt}} {{scene.constraints}}"
                            }
                        }
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        payload = WorkflowAdapter().build_comfyui_payload(job, comfy_file)

        self.assertEqual(payload["prompt"]["6"]["inputs"]["text"], "固定腊肠犬模特 保持毛色稳定 明亮阳台绿植场景 窗边通透顺光")

    def test_workflow_adapter_replaces_current_view_input_tokens(self) -> None:
        product = ProductCatalog().get(self.product_csv, "SKU-001")
        rules = RuleLoader().load(self.config.general_rules_path, self.config.pipeline_rules_path)
        assets = AssetRegistry().build_index(self.model_root, self.scene_root, self.input_root)
        job = JobPlanner().plan(product, rules, assets, self.output_root, views=["back"])[0]
        comfy_file = self.workflow_root / "comfyui_template.json"
        comfy_file.write_text(
            json.dumps(
                {
                    "workflow_id": "pet-comfy",
                    "engine_mode": "comfyui_http",
                    "endpoint": "http://127.0.0.1:8188/prompt",
                    "prompt_template": {
                        "6": {"inputs": {"text": "{{job.view}} {{input.product_view}} {{input.model_view}}"}}
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        payload = WorkflowAdapter().build_comfyui_payload(job, comfy_file)

        self.assertEqual(
            payload["prompt"]["6"]["inputs"]["text"],
            f"back {job.input_images['product_back']} {job.input_images['model_back']}",
        )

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

    @patch("pet_image_tool.workflow.request.urlopen")
    def test_workflow_adapter_runs_openai_image_edit_and_saves_base64_output(self, mock_urlopen) -> None:
        product = ProductCatalog().get(self.product_csv, "SKU-001")
        rules = RuleLoader().load(self.config.general_rules_path, self.config.pipeline_rules_path)
        assets = AssetRegistry().build_index(self.model_root, self.scene_root, self.input_root)
        job = JobPlanner().plan(product, rules, assets, self.output_root, views=["front"])[0]
        openai_file = self.workflow_root / "openai_image_edit.json"
        openai_file.write_text(
            json.dumps(
                {
                    "workflow_id": "openai-image-edit",
                    "engine_mode": "openai_image_edit",
                    "endpoint": "https://api.openai.com/v1/images/edits",
                    "model": "gpt-image-1",
                    "size": "1024x1024",
                    "prompt_template": "{{job.product_name}} {{job.view}} {{model.prompt}} {{scene.prompt}}",
                    "images": ["{{input.product_view}}", "{{input.model_view}}", "{{scene.background}}"],
                    "api_key": "test-key",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        class _Response:
            def __enter__(self):
                return self

            def __exit__(self, exc_type, exc, tb):
                return False

            def read(self):
                return json.dumps({"data": [{"b64_json": base64.b64encode(b"PNGDATA").decode("ascii")}]}).encode("utf-8")

        def fake_urlopen(req, timeout=0):
            self.assertEqual(req.full_url, "https://api.openai.com/v1/images/edits")
            self.assertEqual(req.get_method(), "POST")
            self.assertEqual(req.headers.get("Authorization"), "Bearer test-key")
            body = req.data.decode("utf-8", errors="ignore")
            self.assertIn("gpt-image-1", body)
            self.assertIn("1024x1024", body)
            self.assertIn("海风条纹T恤", body)
            self.assertIn("product_front.png", body)
            self.assertIn("model_front.png", body)
            self.assertIn("background.png", body)
            return _Response()

        mock_urlopen.side_effect = fake_urlopen

        result = WorkflowAdapter().run(job, openai_file)

        self.assertEqual(result.status, "success")
        self.assertEqual(job.output_path.read_bytes(), b"PNGDATA")

    def test_workflow_adapter_builds_openai_image_prompt_with_existing_tokens(self) -> None:
        product = ProductCatalog().get(self.product_csv, "SKU-001")
        rules = RuleLoader().load(self.config.general_rules_path, self.config.pipeline_rules_path)
        assets = AssetRegistry().build_index(self.model_root, self.scene_root, self.input_root)
        job = JobPlanner().plan(product, rules, assets, self.output_root, views=["back"])[0]
        openai_file = self.workflow_root / "openai_image_edit.json"
        openai_file.write_text(
            json.dumps(
                {
                    "workflow_id": "openai-image-edit",
                    "engine_mode": "openai_image_edit",
                    "prompt_template": "{{job.product_name}} {{job.view}} {{input.product_view}} {{input.model_view}}",
                    "images": ["{{input.product_view}}", "{{input.model_view}}"],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        prompt = WorkflowAdapter().build_openai_image_prompt(job, openai_file)

        self.assertIn("海风条纹T恤", prompt)
        self.assertIn("back", prompt)
        self.assertIn("product_back.png", prompt)
        self.assertIn("model_back.png", prompt)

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

    def test_run_manager_stops_before_submitting_remaining_jobs(self) -> None:
        rules = RuleLoader().load(self.config.general_rules_path, self.config.pipeline_rules_path)
        product = ProductCatalog().get(self.product_csv, "SKU-001")
        assets = AssetRegistry().build_index(self.model_root, self.scene_root, self.input_root)
        jobs = JobPlanner().plan(product, rules, assets, self.output_root)
        adapter = CountingAdapter()

        summary = RunManager().run_batch(
            jobs,
            adapter,
            self.workflow_file,
            self.log_root,
            should_stop=lambda: adapter.calls >= 1,
        )

        self.assertEqual(adapter.calls, 1)
        self.assertEqual(summary.succeeded, 1)
        self.assertEqual(summary.failed, len(jobs) - 1)

    def test_run_manager_records_traceable_job_metadata(self) -> None:
        rules = RuleLoader().load(self.config.general_rules_path, self.config.pipeline_rules_path)
        product = ProductCatalog().get(self.product_csv, "SKU-001")
        assets = AssetRegistry().build_index(self.model_root, self.scene_root, self.input_root)
        job = JobPlanner().plan(product, rules, assets, self.output_root, views=["back"])[0]
        adapter = WorkflowAdapter()

        summary = RunManager().run_batch([job], adapter, self.workflow_file, self.log_root)

        self.assertEqual(summary.succeeded, 1)
        connection = sqlite3.connect(self.log_root / "runs.sqlite3")
        try:
            row = connection.execute(
                """
                SELECT product_name, category, subcategory, model_breed, model_id, view,
                       output_path, workflow_template_path, selection_mode, scene_id, status, attempts
                FROM run_logs
                WHERE job_id = ?
                """,
                (job.job_id,),
            ).fetchone()
        finally:
            connection.close()
        self.assertEqual(
            row,
            (
                "海风条纹T恤",
                "春夏休闲上衣",
                "春夏T恤",
                "腊肠",
                "dachshund-main",
                "back",
                str(job.output_path),
                str(self.workflow_file),
                "default",
                job.scene_id,
                "success",
                1,
            ),
        )

    def test_job_planner_archives_under_model_style_name_not_breed_only(self) -> None:
        rules = RuleLoader().load(self.config.general_rules_path, self.config.pipeline_rules_path)
        product = ProductCatalog().get(self.product_csv, "SKU-001")
        assets = AssetRegistry().build_index(self.model_root, self.scene_root, self.input_root)

        job = JobPlanner().plan(product, rules, assets, self.output_root, selection=RenderSelection(model_breed="腊肠"))[0]

        self.assertEqual(job.model_breed, "腊肠")
        self.assertEqual(job.model_id, "dachshund-main")
        self.assertEqual(job.output_path.parent.name, "腊肠固定模特")

    def test_run_manager_migrates_existing_log_schema(self) -> None:
        db_path = self.log_root / "runs.sqlite3"
        self.log_root.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(db_path)
        try:
            connection.execute(
                """
                CREATE TABLE run_logs (
                    job_id TEXT PRIMARY KEY,
                    product_id TEXT NOT NULL,
                    scene_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    attempts INTEGER NOT NULL,
                    error_message TEXT NOT NULL
                )
                """
            )
            connection.commit()
        finally:
            connection.close()
        rules = RuleLoader().load(self.config.general_rules_path, self.config.pipeline_rules_path)
        product = ProductCatalog().get(self.product_csv, "SKU-001")
        assets = AssetRegistry().build_index(self.model_root, self.scene_root, self.input_root)
        job = JobPlanner().plan(product, rules, assets, self.output_root, views=["front"])[0]

        RunManager().run_batch([job], WorkflowAdapter(), self.workflow_file, self.log_root)

        connection = sqlite3.connect(db_path)
        try:
            columns = {row[1] for row in connection.execute("PRAGMA table_info(run_logs)").fetchall()}
            self.assertIn("product_name", columns)
            self.assertIn("output_path", columns)
            product_name = connection.execute("SELECT product_name FROM run_logs WHERE job_id = ?", (job.job_id,)).fetchone()[0]
        finally:
            connection.close()
        self.assertEqual(product_name, "海风条纹T恤")

    @patch("pet_image_tool.run_manager.check_comfyui_endpoint")
    def test_run_manager_preflights_unreachable_comfyui_without_per_job_retries(self, mock_check) -> None:
        mock_check.return_value = ComfyUIHealth(ok=False, endpoint="http://127.0.0.1:8188", message="connection refused")
        comfy_file = self.workflow_root / "comfyui_unreachable.json"
        comfy_file.write_text(
            json.dumps(
                {
                    "workflow_id": "pet-comfy",
                    "engine_mode": "comfyui_http",
                    "endpoint": "http://127.0.0.1:8188/prompt",
                    "production_requirements": {"enabled": True},
                    "prompt_template": {},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        rules = RuleLoader().load(self.config.general_rules_path, self.config.pipeline_rules_path)
        product = ProductCatalog().get(self.product_csv, "SKU-001")
        assets = AssetRegistry().build_index(self.model_root, self.scene_root, self.input_root)
        jobs = JobPlanner().plan(product, rules, assets, self.output_root, views=["front"])
        adapter = WorkflowAdapter(fail_once=True)

        summary = RunManager().run_batch(jobs, adapter, comfy_file, self.log_root)

        self.assertEqual(summary.succeeded, 0)
        self.assertEqual(summary.failed, len(jobs))
        self.assertEqual(adapter.attempts_by_job, {})
        connection = sqlite3.connect(self.log_root / "runs.sqlite3")
        try:
            rows = connection.execute("SELECT status, attempts, error_message FROM run_logs").fetchall()
        finally:
            connection.close()
        self.assertTrue(all(row[0] == "failed" for row in rows))
        self.assertTrue(all(row[1] == 0 for row in rows))
        self.assertTrue(all("ComfyUI preflight failed" in row[2] for row in rows))

    @patch.dict(os.environ, {}, clear=True)
    def test_run_manager_preflights_openai_image_missing_key_without_per_job_retries(self) -> None:
        openai_file = self.workflow_root / "openai_missing_key.json"
        openai_file.write_text(
            json.dumps(
                {
                    "workflow_id": "openai-image",
                    "engine_mode": "openai_image_edit",
                    "model": "gpt-image-1",
                    "prompt_template": "{{job.product_name}}",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        rules = RuleLoader().load(self.config.general_rules_path, self.config.pipeline_rules_path)
        product = ProductCatalog().get(self.product_csv, "SKU-001")
        assets = AssetRegistry().build_index(self.model_root, self.scene_root, self.input_root)
        jobs = JobPlanner().plan(product, rules, assets, self.output_root, views=["front"])

        summary = RunManager().run_batch(jobs, WorkflowAdapter(), openai_file, self.log_root)

        self.assertEqual(summary.succeeded, 0)
        self.assertEqual(summary.failed, len(jobs))
        connection = sqlite3.connect(self.log_root / "runs.sqlite3")
        try:
            rows = connection.execute("SELECT attempts, error_message FROM run_logs").fetchall()
        finally:
            connection.close()
        self.assertTrue(all(row[0] == 0 for row in rows))
        self.assertTrue(all("OPENAI_API_KEY" in row[1] for row in rows))

    def test_run_manager_blocks_comfyui_workflow_without_reference_control_requirements(self) -> None:
        workflow = self.workflow_root / "plain_comfyui.json"
        workflow.write_text(
            json.dumps(
                {
                    "workflow_id": "plain-comfyui",
                    "engine_mode": "comfyui_http",
                    "endpoint": "http://127.0.0.1:8188/prompt",
                    "prompt_template": {},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        jobs = PipelineService().plan_jobs(self.config, self.input_root, "SKU-001")[:1]
        adapter = CountingAdapter()

        summary = RunManager().run_batch(jobs, adapter, workflow, self.log_root)

        self.assertEqual(summary.failed, 1)
        self.assertEqual(adapter.calls, 0)
        connection = sqlite3.connect(summary.log_path)
        try:
            row = connection.execute("SELECT error_message FROM run_logs WHERE job_id = ?", (jobs[0].job_id,)).fetchone()
        finally:
            connection.close()
        self.assertIn("WORKFLOW_NOT_PRODUCTION_READY", row[0])

    def test_production_requirement_issues_report_missing_nodes_and_model_files(self) -> None:
        workflow = self.workflow_root / "reference_control.json"
        workflow.write_text(
            json.dumps(
                {
                    "workflow_id": "reference-control",
                    "engine_mode": "comfyui_http",
                    "endpoint": "http://127.0.0.1:8188/prompt",
                    "production_requirements": {
                        "enabled": True,
                        "required_comfyui_nodes": ["IPAdapterAdvanced", "ControlNetLoader"],
                        "required_local_files": [
                            {
                                "label": "IPAdapter SD1.5",
                                "paths": ["runtime/ComfyUI/models/ipadapter/ip-adapter_sd15.safetensors"],
                            }
                        ],
                    },
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        issues = production_requirement_issues(workflow, object_info={"ControlNetLoader": {}})

        self.assertTrue(any(issue.code == "REQUIRED_MODEL_FILE_MISSING" for issue in issues))
        self.assertTrue(any(issue.code == "REQUIRED_COMFYUI_NODE_MISSING" and "IPAdapterAdvanced" in issue.message for issue in issues))

    @patch("pet_image_tool.service.check_comfyui_endpoint")
    def test_pipeline_service_preflight_reports_jobs_views_assets_and_engine_issue(self, mock_check) -> None:
        mock_check.return_value = ComfyUIHealth(ok=False, endpoint="http://127.0.0.1:8188", message="connection refused")
        config = AppConfig(
            general_rules_path=self.config.general_rules_path,
            pipeline_rules_path=self.config.pipeline_rules_path,
            product_data_path=self.config.product_data_path,
            model_library_path=self.config.model_library_path,
            scene_library_path=self.config.scene_library_path,
            output_root=self.config.output_root,
            log_root=self.config.log_root,
            workflow_template_path=self.workflow_root / "comfyui_starter.json",
        )
        config.workflow_template_path.write_text(
            json.dumps(
                {
                    "workflow_id": "pet-comfy",
                    "engine_mode": "comfyui_http",
                    "endpoint": "http://127.0.0.1:8188/prompt",
                    "views": ["front", "back"],
                    "prompt_template": {},
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        report = PipelineService().preflight(config, self.input_root, "SKU-001")

        self.assertFalse(report.passed)
        self.assertEqual(report.job_count, 4)
        self.assertEqual(report.views, ["back", "front"])
        self.assertEqual(report.model_breeds, ["腊肠"])
        self.assertEqual(report.scenes, ["沙滩度假", "阳台绿植"])
        self.assertTrue(any(issue.code == "COMFYUI_UNREACHABLE" for issue in report.issues))

    @patch.dict(os.environ, {}, clear=True)
    def test_pipeline_service_preflight_reports_openai_image_missing_api_key(self) -> None:
        openai_file = self.workflow_root / "openai_missing_key.json"
        openai_file.write_text(
            json.dumps(
                {
                    "workflow_id": "openai-image",
                    "engine_mode": "openai_image_edit",
                    "model": "gpt-image-1",
                    "prompt_template": "{{job.product_name}}",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        config = AppConfig(
            general_rules_path=self.config.general_rules_path,
            pipeline_rules_path=self.config.pipeline_rules_path,
            product_data_path=self.config.product_data_path,
            model_library_path=self.config.model_library_path,
            scene_library_path=self.config.scene_library_path,
            output_root=self.config.output_root,
            log_root=self.config.log_root,
            workflow_template_path=openai_file,
        )

        report = PipelineService().preflight(config, self.input_root, "SKU-001")

        self.assertFalse(report.passed)
        self.assertEqual(report.job_count, 2)
        self.assertTrue(any(issue.code == "OPENAI_API_KEY_MISSING" for issue in report.issues))

    def test_pipeline_service_preflight_reports_planning_error_without_throwing(self) -> None:
        missing_input_root = self.root / "missing_inputs"
        missing_input_root.mkdir()

        report = PipelineService().preflight(self.config, missing_input_root, "SKU-001")

        self.assertFalse(report.passed)
        self.assertEqual(report.job_count, 0)
        self.assertTrue(any(issue.code == "PLANNING_ERROR" and "Missing required input images" in issue.message for issue in report.issues))

    def test_pipeline_service_formats_preflight_report_for_display(self) -> None:
        report = PipelineService().preflight(self.config, self.input_root, "SKU-001")

        text = PipelineService.format_preflight_report(report)

        self.assertIn("预检", text)
        self.assertIn("任务", text)
        self.assertIn("视角", text)
        self.assertIn("模特", text)

    def test_pipeline_service_lists_manual_selection_options(self) -> None:
        options = PipelineService().list_selection_options(self.config, self.input_root)

        self.assertEqual(options.model_breeds, ["德文猫", "腊肠", "贵宾"])
        self.assertEqual(options.scenes, ["沙滩度假", "阳台绿植"])

    def test_batch_discovery_finds_product_folders_for_validation(self) -> None:
        batch_root = self.root / "batch_inputs"
        good = batch_root / "彩虹流苏小背心"
        bad = batch_root / "不完整产品"
        good.mkdir(parents=True)
        bad.mkdir(parents=True)
        for name in ["product_front", "product_back", "product_side", "model_front", "model_back", "model_side"]:
            make_image(good / f"{name}.png", "blue")
        make_image(bad / "product_front.png", "red")

        found = discover_product_inputs(batch_root)

        self.assertEqual([item.product_name for item in found], ["不完整产品", "彩虹流苏小背心"])
        self.assertEqual([item.input_root for item in found], [bad, good])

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
        self.assertEqual(summary.item_summaries[0].job_summary.succeeded, 4)

    def test_pipeline_service_batch_run_uses_manual_selection(self) -> None:
        batch_root = self.root / "batch_inputs_manual"
        good = batch_root / "海风条纹T恤"
        good.mkdir(parents=True)
        for name in ["product_front", "product_back", "product_side", "model_front", "model_back", "model_side"]:
            make_image(good / f"{name}.png", "blue")
        service = PipelineService()

        summary = service.run_batch(
            self.config,
            batch_root,
            selection=RenderSelection(model_breed="贵宾", scene_names=["沙滩度假"]),
        )

        self.assertEqual(summary.products_succeeded, 1)
        connection = sqlite3.connect(self.log_root / "runs.sqlite3")
        try:
            rows = connection.execute("SELECT model_breed, scene_id, selection_mode FROM run_logs").fetchall()
        finally:
            connection.close()
        self.assertEqual(set(rows), {("贵宾", "沙滩度假", "manual")})

    def test_pipeline_service_batch_continues_after_product_input_failure(self) -> None:
        batch_root = self.root / "batch_inputs_partial_failure"
        good = batch_root / "海风条纹T恤"
        bad = batch_root / "缺图产品"
        good.mkdir(parents=True)
        bad.mkdir(parents=True)
        for name in ["product_front", "product_back", "product_side", "model_front", "model_back", "model_side"]:
            make_image(good / f"{name}.png", "blue")
        make_image(bad / "product_front.png", "red")

        summary = PipelineService().run_batch(self.config, batch_root)

        self.assertEqual(summary.products_total, 2)
        self.assertEqual(summary.products_succeeded, 1)
        self.assertEqual(summary.products_failed, 1)
        failed = [item for item in summary.item_summaries if item.error_message]
        self.assertEqual(len(failed), 1)
        self.assertIn("Missing required input images", failed[0].error_message)

    def test_pipeline_service_batch_counts_product_failed_when_all_jobs_fail(self) -> None:
        batch_root = self.root / "batch_inputs_job_failure"
        good = batch_root / "海风条纹T恤"
        good.mkdir(parents=True)
        for name in ["product_front", "product_back", "product_side", "model_front", "model_back", "model_side"]:
            make_image(good / f"{name}.png", "blue")
        service = PipelineService()
        service.run_manager.run_batch = lambda *args, **kwargs: BatchRunSummary(
            total=2,
            succeeded=0,
            failed=2,
            log_path=self.log_root / "runs.sqlite3",
        )

        summary = service.run_batch(self.config, batch_root)

        self.assertEqual(summary.products_succeeded, 0)
        self.assertEqual(summary.products_failed, 1)

    def test_pipeline_service_batch_reuses_rule_catalog_and_asset_indexes(self) -> None:
        batch_root = self.root / "batch_inputs_cached"
        for product_name in ["海风条纹T恤", "海风条纹T恤-副本"]:
            folder = batch_root / product_name
            folder.mkdir(parents=True)
            for name in ["product_front", "product_back", "product_side", "model_front", "model_back", "model_side"]:
                make_image(folder / f"{name}.png", "blue")
        service = PipelineService()
        calls = {"rules": 0, "assets": 0, "products": 0}
        original_rules_load = service.rule_loader.load
        original_assets_index = service.registry.build_index
        original_resolve = service.resolve_product

        def counting_rules(*args, **kwargs):
            calls["rules"] += 1
            return original_rules_load(*args, **kwargs)

        def counting_assets(*args, **kwargs):
            calls["assets"] += 1
            return original_assets_index(*args, **kwargs)

        def counting_resolve(*args, **kwargs):
            calls["products"] += 1
            return original_resolve(self.config, "海风条纹T恤")

        service.rule_loader.load = counting_rules
        service.registry.build_index = counting_assets
        service.resolve_product = counting_resolve

        service.run_batch(self.config, batch_root)

        self.assertEqual(calls["rules"], 1)
        self.assertEqual(calls["assets"], 1)
        self.assertEqual(calls["products"], 2)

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
        self.assertEqual(template["views"], ["front", "back", "side"])
        template_text = json.dumps(template, ensure_ascii=False)
        self.assertEqual(template["prompt_template"]["20"]["class_type"], "VAEEncode")
        self.assertEqual(template["prompt_template"]["20"]["inputs"]["pixels"], ["11", 0])
        for token in [
            "{{scene.background}}",
            "{{job.scene_id}}",
            "{{job.view}}",
            "{{job.product_name}}",
            "{{input.product_view}}",
            "{{input.model_view}}",
            "{{rule.light}}",
            "{{rule.elements}}",
            "{{rule.focus}}",
            "{{prompt.positive}}",
            "{{prompt.negative}}",
            "{{anchor.rules}}",
            "{{model.prompt}}",
            "{{model.constraints}}",
            "{{scene.prompt}}",
            "{{scene.constraints}}",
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

    def test_audit_outputs_marks_successful_outputs_pending_manual_review(self) -> None:
        service = PipelineService()
        run_summary = service.run(self.config, self.input_root, "SKU-001")

        report = service.audit_outputs(self.config, min_width=16, min_height=16)
        manifest_path = service.write_review_manifest(self.config, report)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

        self.assertEqual(run_summary.succeeded, 4)
        self.assertTrue(report.passed)
        self.assertEqual(report.total, 4)
        self.assertEqual(report.ready_for_review, 4)
        self.assertTrue(all(item.review_status == "pending_review" for item in report.items))
        self.assertEqual(manifest["summary"]["pending_review"], 4)
        self.assertEqual(manifest["items"][0]["manual_status"], "")
        self.assertEqual(manifest["items"][0]["input_root"], str(self.input_root))

    def test_audit_outputs_marks_missing_output_for_regeneration(self) -> None:
        service = PipelineService()
        service.run(self.config, self.input_root, "SKU-001")
        first_output = next(self.output_root.rglob("*.png"))
        first_output.unlink()

        report = service.audit_outputs(self.config, min_width=16, min_height=16)

        self.assertFalse(report.passed)
        self.assertEqual(report.needs_regeneration, 1)
        missing_items = [item for item in report.items if item.review_status == "needs_regeneration"]
        self.assertEqual(len(missing_items), 1)
        self.assertIn("OUTPUT_MISSING", missing_items[0].issues)

    def test_audit_outputs_flags_low_product_reference_similarity(self) -> None:
        service = PipelineService()
        service.run(self.config, self.input_root, "SKU-001")
        outputs = list(self.output_root.rglob("*.png"))
        for output in outputs:
            view = "back" if "-back" in output.name else "side" if "-side" in output.name else "front"
            with Image.open(self.input_root / f"product_{view}.png") as image:
                image.convert("RGB").save(output)
        first_output = outputs[0]
        make_image(first_output, "black")

        report = service.audit_outputs(
            self.config,
            min_width=16,
            min_height=16,
            min_product_similarity=0.95,
        )
        flagged = [item for item in report.items if "PRODUCT_REFERENCE_LOW_SIMILARITY" in item.issues]

        self.assertFalse(report.passed)
        self.assertEqual(len(flagged), 1)
        self.assertLess(flagged[0].product_similarity_score, 0.95)

    def test_audit_outputs_flags_view_anchor_mismatch_with_visual_classifier(self) -> None:
        service = PipelineService()
        service.run(self.config, self.input_root, "SKU-001")
        output_names = [output.name for output in self.output_root.rglob("*.png")]
        classifier = StubBundleClassifier({name: ("model", "side", 0.92) for name in output_names})

        report = service.audit_outputs(
            self.config,
            min_width=16,
            min_height=16,
            view_classifier=classifier,
        )
        flagged = [item for item in report.items if item.view == "front"]

        self.assertFalse(report.passed)
        self.assertTrue(flagged)
        self.assertTrue(all("VIEW_ANCHOR_MISMATCH" in item.issues for item in flagged))
        self.assertEqual(flagged[0].detected_view, "side")
        self.assertEqual(flagged[0].detected_subject, "model")
        self.assertEqual(flagged[0].view_confidence, 0.92)

    def test_review_manifest_includes_visual_anchor_audit_fields(self) -> None:
        service = PipelineService()
        service.run(self.config, self.input_root, "SKU-001")
        classifier = StubBundleClassifier({output.name: ("model", "front", 0.88) for output in self.output_root.rglob("*.png")})

        report = service.audit_outputs(
            self.config,
            min_width=16,
            min_height=16,
            view_classifier=classifier,
        )
        manifest_path = service.write_review_manifest(self.config, report)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        item = manifest["items"][0]

        self.assertIn("detected_subject", item)
        self.assertIn("detected_view", item)
        self.assertIn("view_confidence", item)

    def test_export_review_manifest_csv_writes_operational_columns(self) -> None:
        service = PipelineService()
        service.run(self.config, self.input_root, "SKU-001")
        report = service.audit_outputs(self.config, min_width=16, min_height=16)
        service.write_review_manifest(self.config, report)

        csv_path = service.export_review_manifest_csv(self.config)
        rows = list(csv.DictReader(csv_path.open(newline="", encoding="utf-8-sig")))

        self.assertEqual(len(rows), 4)
        self.assertEqual(rows[0]["product_name"], "海风条纹T恤")
        self.assertIn("review_status", rows[0])
        self.assertIn("detected_view", rows[0])
        self.assertIn("output_path", rows[0])

    def test_review_manifest_exports_product_semantic_audit_dimensions(self) -> None:
        service = PipelineService()
        service.run(self.config, self.input_root, "SKU-001")
        report = service.audit_outputs(self.config, min_width=16, min_height=16)
        manifest_path = service.write_review_manifest(self.config, report)
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        item = manifest["items"][0]

        csv_path = service.export_review_manifest_csv(self.config)
        rows = list(csv.DictReader(csv_path.open(newline="", encoding="utf-8-sig")))

        self.assertEqual(
            item["product_semantic_checks"],
            {
                "color": "manual_review_required",
                "print_pattern": "manual_review_required",
                "silhouette": "manual_review_required",
                "material_texture": "manual_review_required",
                "structural_details": "manual_review_required",
            },
        )
        self.assertEqual(rows[0]["product_semantic_checks"], "color:manual_review_required;print_pattern:manual_review_required;silhouette:manual_review_required;material_texture:manual_review_required;structural_details:manual_review_required")

    def test_export_review_manifest_csv_backfills_legacy_review_fields(self) -> None:
        service = PipelineService()
        service.run(self.config, self.input_root, "SKU-001")
        report = service.audit_outputs(self.config, min_width=16, min_height=16)
        manifest_path = service.write_review_manifest(self.config, report)
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        payload["items"][0].pop("product_semantic_checks")
        payload["items"][0].pop("generation_engine")
        manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        csv_path = service.export_review_manifest_csv(self.config)
        rows = list(csv.DictReader(csv_path.open(newline="", encoding="utf-8-sig")))
        refreshed = json.loads(manifest_path.read_text(encoding="utf-8"))

        self.assertEqual(rows[0]["generation_engine"], "pipeline")
        self.assertIn("color:manual_review_required", rows[0]["product_semantic_checks"])
        self.assertEqual(refreshed["items"][0]["generation_engine"], "pipeline")
        self.assertEqual(refreshed["items"][0]["product_semantic_checks"]["color"], "manual_review_required")

    def test_import_imagegen_output_adds_pending_review_manifest_item_and_csv_row(self) -> None:
        service = PipelineService()
        output_path = self.output_root / "imagegen" / "front.png"
        output_path.parent.mkdir(parents=True)
        make_image(output_path, "white")

        manifest_path = service.import_imagegen_output_to_review(
            self.config,
            product_name="海风条纹T恤",
            model_breed="贵宾",
            scene_id="秋日街头",
            view="front",
            output_path=output_path,
            input_root=self.input_root,
            prompt_summary="product-mockup front view with exact stripe placement",
            reference_images=[self.input_root / "product_front.png", self.input_root / "model_front.png"],
        )
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        csv_path = service.export_review_manifest_csv(self.config)
        rows = list(csv.DictReader(csv_path.open(newline="", encoding="utf-8-sig")))

        self.assertEqual(payload["summary"]["pending_review"], 1)
        self.assertEqual(payload["items"][0]["run_status"], "imagegen_success")
        self.assertEqual(payload["items"][0]["review_status"], "pending_review")
        self.assertEqual(payload["items"][0]["width"], 32)
        self.assertEqual(payload["items"][0]["height"], 32)
        self.assertEqual(payload["items"][0]["generation_engine"], "imagegen")
        self.assertEqual(payload["items"][0]["prompt_summary"], "product-mockup front view with exact stripe placement")
        self.assertEqual(
            payload["items"][0]["reference_images"],
            [str(self.input_root / "product_front.png"), str(self.input_root / "model_front.png")],
        )
        self.assertEqual(payload["items"][0]["product_semantic_checks"]["color"], "manual_review_required")
        self.assertEqual(rows[0]["generation_engine"], "imagegen")
        self.assertEqual(rows[0]["prompt_summary"], "product-mockup front view with exact stripe placement")
        self.assertIn("product_front.png", rows[0]["reference_images"])

    def test_export_imagegen_job_package_writes_prompt_and_reference_manifest(self) -> None:
        service = PipelineService()

        package_path = service.export_imagegen_job_package(
            self.config,
            input_root=self.input_root,
            product_ref="SKU-001",
            max_jobs=2,
        )
        rows = [json.loads(line) for line in package_path.read_text(encoding="utf-8").splitlines()]

        self.assertEqual(package_path, self.log_root / "imagegen_jobs.jsonl")
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["generation_engine"], "imagegen")
        self.assertEqual(rows[0]["product_name"], "海风条纹T恤")
        self.assertEqual(rows[0]["view"], "front")
        self.assertIn("Use case: product-mockup", rows[0]["prompt"])
        self.assertIn("海风条纹T恤", rows[0]["prompt_summary"])
        self.assertEqual(
            [item["role"] for item in rows[0]["reference_images"]],
            ["product_anchor_view", "fixed_model_view", "garment_fit_reference", "scene_background"],
        )
        self.assertEqual(rows[0]["product_anchor_view"], "back")
        self.assertEqual(rows[0]["reference_images"][0]["path"], str(self.input_root / "product_back.png"))
        self.assertEqual(rows[0]["reference_images"][1]["path"], str(self.model_root / "dog" / "腊肠" / "dachshund-main" / "reference.png"))
        self.assertEqual(rows[0]["reference_images"][2]["path"], str(self.input_root / "model_front.png"))
        self.assertIn("Model view: front", rows[0]["prompt"])
        self.assertIn("Product anchor view: back", rows[0]["prompt"])
        self.assertIn("Fixed model identity reference", rows[0]["prompt"])
        self.assertIn("Garment fit reference", rows[0]["prompt"])
        self.assertIn("--import-imagegen-output", rows[0]["import_command"])
        self.assertIn("--imagegen-prompt-summary", rows[0]["import_command"])

    def test_export_imagegen_batch_job_package_writes_all_product_jobs(self) -> None:
        batch_root = self.root / "batch"
        product_root = batch_root / "海风条纹T恤"
        product_root.mkdir(parents=True)
        for image in self.input_root.glob("*.png"):
            shutil.copy2(image, product_root / image.name)
        service = PipelineService()

        package_path = service.export_imagegen_batch_job_package(self.config, batch_root=batch_root)
        rows = [json.loads(line) for line in package_path.read_text(encoding="utf-8").splitlines()]

        self.assertEqual(package_path, self.log_root / "imagegen_batch_jobs.jsonl")
        self.assertEqual(len(rows), 4)
        self.assertEqual({row["product_name"] for row in rows}, {"海风条纹T恤"})
        self.assertEqual({row["generation_engine"] for row in rows}, {"imagegen"})
        self.assertTrue(all("reference_images" in row for row in rows))

    def test_export_imagegen_batch_job_package_uses_custom_output_root(self) -> None:
        batch_root = self.root / "batch_custom_output"
        product_root = batch_root / "海风条纹T恤"
        product_root.mkdir(parents=True)
        for image in self.input_root.glob("*.png"):
            shutil.copy2(image, product_root / image.name)
        custom_output_root = self.root / "custom-imagegen-output"

        package_path = PipelineService().export_imagegen_batch_job_package(
            self.config,
            batch_root=batch_root,
            output_root=custom_output_root,
        )
        rows = [json.loads(line) for line in package_path.read_text(encoding="utf-8").splitlines()]

        self.assertTrue(rows)
        self.assertTrue(all(str(row["output_path"]).startswith(str(custom_output_root)) for row in rows))

    def test_export_imagegen_batch_job_package_handles_thirty_plus_jobs_without_generation(self) -> None:
        self.workflow_file.write_text(
            json.dumps(
                {
                    "workflow_id": "spring-summer-top",
                    "supported_subcategories": ["春夏T恤", "马甲"],
                    "views": ["front", "back", "side"],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        with self.product_csv.open("a", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(
                fh,
                fieldnames=["product_id", "product_name", "category", "subcategory", "style", "festival"],
            )
            for index in range(5):
                writer.writerow(
                    {
                        "product_id": f"SKU-STRESS-{index}",
                        "product_name": f"批量压测T恤{index}",
                        "category": "春夏休闲上衣",
                        "subcategory": "春夏T恤",
                        "style": "清新居家",
                        "festival": "",
                    }
                )
        batch_root = self.root / "batch_stress"
        for index in range(5):
            product_root = batch_root / f"批量压测T恤{index}"
            product_root.mkdir(parents=True)
            for image in self.input_root.glob("*.png"):
                shutil.copy2(image, product_root / image.name)

        package_path = PipelineService().export_imagegen_batch_job_package(self.config, batch_root=batch_root)
        rows = [json.loads(line) for line in package_path.read_text(encoding="utf-8").splitlines()]

        self.assertEqual(len(rows), 30)
        self.assertEqual(len({row["product_name"] for row in rows}), 5)
        self.assertEqual({row["model_view"] for row in rows}, {"front", "back", "side"})
        self.assertEqual({row["generation_engine"] for row in rows}, {"imagegen"})

    def test_imagegen_batch_status_and_import_existing_outputs(self) -> None:
        service = PipelineService()
        package_path = self.log_root / "imagegen_batch_jobs.jsonl"
        output_one = self.output_root / "imagegen" / "front.png"
        output_two = self.output_root / "imagegen" / "back.png"
        output_one.parent.mkdir(parents=True)
        make_image(output_one, "white")
        rows = [
            {
                "generation_engine": "imagegen",
                "product_name": "海风条纹T恤",
                "model_breed": "贵宾",
                "scene_id": "秋日街头",
                "view": "front",
                "input_root": str(self.input_root),
                "output_path": str(output_one),
                "prompt_summary": "front prompt",
                "reference_images": [{"role": "product_anchor_view", "path": str(self.input_root / "product_back.png")}],
            },
            {
                "generation_engine": "imagegen",
                "product_name": "海风条纹T恤",
                "model_breed": "贵宾",
                "scene_id": "秋日街头",
                "view": "back",
                "input_root": str(self.input_root),
                "output_path": str(output_two),
                "prompt_summary": "back prompt",
                "reference_images": [{"role": "product_anchor_view", "path": str(self.input_root / "product_front.png")}],
            },
        ]
        package_path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows), encoding="utf-8")

        status_before = service.imagegen_batch_status(self.config, package_path)
        import_summary = service.import_imagegen_batch_outputs(self.config, package_path)
        status_after = service.imagegen_batch_status(self.config, package_path)
        payload = json.loads((self.log_root / "review_manifest.json").read_text(encoding="utf-8"))

        self.assertEqual(status_before["total"], 2)
        self.assertEqual(status_before["output_exists"], 1)
        self.assertEqual(status_before["imported"], 0)
        self.assertEqual(status_before["missing_outputs"], 1)
        self.assertEqual(status_before["diagnostic_type"], "imagegen_pressure_or_partial_generation")
        self.assertIn("$imagegen", status_before["diagnostic_message"])
        self.assertEqual(status_before["missing_items"][0]["view"], "back")
        self.assertEqual(import_summary["imported"], 1)
        self.assertEqual(import_summary["skipped_missing"], 1)
        self.assertEqual(status_after["imported"], 1)
        self.assertEqual(payload["summary"]["pending_review"], 1)
        self.assertEqual(payload["items"][0]["prompt_summary"], "front prompt")
        self.assertEqual(payload["items"][0]["reference_images"], [str(self.input_root / "product_back.png")])

    def test_export_delivery_package_copies_only_pending_imagegen_review_items(self) -> None:
        service = PipelineService()
        approved_output = self.output_root / "imagegen" / "front-v2.png"
        rejected_output = self.output_root / "imagegen" / "front-old.png"
        for output in [approved_output, rejected_output]:
            output.parent.mkdir(parents=True, exist_ok=True)
            make_image(output, "white")
        service.import_imagegen_output_to_review(
            self.config,
            product_name="海风条纹T恤",
            model_breed="贵宾",
            scene_id="秋日街头",
            view="front",
            output_path=rejected_output,
            input_root=self.input_root,
        )
        payload = json.loads((self.log_root / "review_manifest.json").read_text(encoding="utf-8"))
        payload["items"][0]["review_status"] = "needs_regeneration"
        payload["items"][0]["manual_status"] = "regenerate"
        payload["summary"] = service._review_summary(payload["items"])
        (self.log_root / "review_manifest.json").write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        service.import_imagegen_output_to_review(
            self.config,
            product_name="海风条纹T恤",
            model_breed="贵宾",
            scene_id="秋日街头",
            view="front",
            output_path=approved_output,
            input_root=self.input_root,
        )
        stale_file = self.output_root / "delivery" / "99-stale.png"
        stale_file.parent.mkdir(parents=True, exist_ok=True)
        make_image(stale_file, "black")

        package_root = service.export_delivery_package(
            self.config,
            product_name="海风条纹T恤",
            model_breed="贵宾",
            output_root=self.output_root / "delivery",
        )
        manifest = json.loads((package_root / "manifest.json").read_text(encoding="utf-8"))

        self.assertEqual(package_root, self.output_root / "delivery")
        self.assertEqual(len(manifest["items"]), 1)
        self.assertEqual(manifest["items"][0]["review_output_path"], str(approved_output))
        self.assertIn("qa_expectations", manifest["items"][0])
        self.assertIn("required", manifest["items"][0]["qa_expectations"])
        self.assertIn("forbidden", manifest["items"][0]["qa_expectations"])
        self.assertTrue(Path(manifest["items"][0]["delivery_path"]).exists())
        self.assertTrue((package_root / "00-delivery-contact-sheet.png").exists())
        self.assertTrue(Path(manifest["qa_sheet"]).exists())
        self.assertTrue((package_root / "00-reference-qa-sheet.png").exists())
        self.assertTrue((package_root / "交付清单.md").exists())
        checklist_text = (package_root / "交付清单.md").read_text(encoding="utf-8")
        self.assertIn("视角质检标准", checklist_text)
        self.assertIn("应检查", checklist_text)
        self.assertIn("禁止", checklist_text)
        self.assertFalse(stale_file.exists())

    def test_validate_delivery_package_checks_manifest_files_and_qa_standards(self) -> None:
        service = PipelineService()
        output_path = self.output_root / "imagegen" / "front-v2.png"
        output_path.parent.mkdir(parents=True, exist_ok=True)
        make_image(output_path, "white")
        service.import_imagegen_output_to_review(
            self.config,
            product_name="海风条纹T恤",
            model_breed="贵宾",
            scene_id="秋日街头",
            view="front",
            output_path=output_path,
            input_root=self.input_root,
        )
        package_root = service.export_delivery_package(
            self.config,
            product_name="海风条纹T恤",
            model_breed="贵宾",
            output_root=self.output_root / "delivery",
        )

        report = service.validate_delivery_package(package_root)

        self.assertTrue(report.passed)
        self.assertEqual(report.item_count, 1)
        self.assertEqual(report.file_count, 5)
        self.assertEqual(report.issues, [])

        (package_root / "00-reference-qa-sheet.png").unlink()
        broken_report = service.validate_delivery_package(package_root)

        self.assertFalse(broken_report.passed)
        self.assertIn("QA_SHEET_MISSING", broken_report.issues)

    def test_review_quality_issues_are_written_to_manifest_and_csv(self) -> None:
        service = PipelineService()
        service.run(self.config, self.input_root, "SKU-001")
        report = service.audit_outputs(self.config, min_width=16, min_height=16)
        service.write_review_manifest(self.config, report)
        job_id = report.items[0].job_id

        service.update_review_manifest_quality_issues(
            self.config,
            job_id=job_id,
            quality_issues=["product_detail", "view_anchor"],
            note="花纹和视角需要复核",
        )
        payload = json.loads((self.log_root / "review_manifest.json").read_text(encoding="utf-8"))
        updated = [item for item in payload["items"] if item["job_id"] == job_id][0]
        csv_path = service.export_review_manifest_csv(self.config)
        rows = list(csv.DictReader(csv_path.open(newline="", encoding="utf-8-sig")))
        row = [item for item in rows if item["job_id"] == job_id][0]

        self.assertEqual(updated["review_status"], "revision_requested")
        self.assertEqual(updated["quality_issues"], ["product_detail", "view_anchor"])
        self.assertEqual(updated["review_note"], "花纹和视角需要复核")
        self.assertEqual(payload["summary"]["revision_requested"], 1)
        self.assertEqual(row["quality_issues"], "product_detail;view_anchor")

    def test_review_quality_issues_can_be_cleared_back_to_pending_review(self) -> None:
        service = PipelineService()
        service.run(self.config, self.input_root, "SKU-001")
        report = service.audit_outputs(self.config, min_width=16, min_height=16)
        service.write_review_manifest(self.config, report)
        job_id = report.items[0].job_id

        service.update_review_manifest_quality_issues(
            self.config,
            job_id=job_id,
            quality_issues=["garment_fit"],
            note="版型待复核",
        )
        service.update_review_manifest_quality_issues(self.config, job_id=job_id, quality_issues=[], note="")
        payload = json.loads((self.log_root / "review_manifest.json").read_text(encoding="utf-8"))
        updated = [item for item in payload["items"] if item["job_id"] == job_id][0]

        self.assertEqual(updated["quality_issues"], [])
        self.assertEqual(updated["review_status"], "pending_review")
        self.assertEqual(updated["manual_status"], "")
        self.assertEqual(payload["summary"]["pending_review"], 4)

    def test_update_review_manifest_status_marks_item_and_recomputes_summary(self) -> None:
        service = PipelineService()
        service.run(self.config, self.input_root, "SKU-001")
        report = service.audit_outputs(self.config, min_width=16, min_height=16)
        service.write_review_manifest(self.config, report)
        job_id = report.items[0].job_id

        manifest_path = service.update_review_manifest_status(
            self.config,
            job_id=job_id,
            manual_status="approved",
            note="可上架",
        )
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        updated = [item for item in payload["items"] if item["job_id"] == job_id][0]

        self.assertEqual(updated["manual_status"], "approved")
        self.assertEqual(updated["review_status"], "approved")
        self.assertEqual(updated["review_note"], "可上架")
        self.assertEqual(payload["summary"]["approved"], 1)
        self.assertEqual(payload["summary"]["pending_review"], 3)

    def test_update_review_manifest_status_can_request_regeneration(self) -> None:
        service = PipelineService()
        service.run(self.config, self.input_root, "SKU-001")
        report = service.audit_outputs(self.config, min_width=16, min_height=16)
        service.write_review_manifest(self.config, report)
        job_id = report.items[0].job_id

        service.update_review_manifest_status(self.config, job_id=job_id, manual_status="regenerate", note="衣服正面不一致")
        payload = json.loads((self.log_root / "review_manifest.json").read_text(encoding="utf-8"))
        updated = [item for item in payload["items"] if item["job_id"] == job_id][0]

        self.assertEqual(updated["review_status"], "needs_regeneration")
        self.assertIn("MANUAL_REGENERATE", updated["issues"])
        self.assertEqual(payload["summary"]["needs_regeneration"], 1)

    def test_delete_review_manifest_item_removes_it_from_review_and_regeneration_queue(self) -> None:
        service = PipelineService()
        service.run(self.config, self.input_root, "SKU-001")
        report = service.audit_outputs(self.config, min_width=16, min_height=16)
        service.write_review_manifest(self.config, report)
        job_id = report.items[0].job_id
        output_path = report.items[0].output_path

        service.update_review_manifest_status(self.config, job_id=job_id, manual_status="regenerate", note="不需要这张")
        manifest_path = service.delete_review_manifest_item(self.config, job_id=job_id)
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))

        self.assertNotIn(job_id, [item["job_id"] for item in payload["items"]])
        self.assertEqual(payload["summary"]["total"], len(report.items) - 1)
        self.assertEqual(len(service._select_review_regeneration_items(payload, include_auto_failed=False)), 0)
        self.assertTrue(output_path.exists())

    def test_delete_all_review_manifest_items_clears_review_without_deleting_outputs(self) -> None:
        service = PipelineService()
        service.run(self.config, self.input_root, "SKU-001")
        report = service.audit_outputs(self.config, min_width=16, min_height=16)
        service.write_review_manifest(self.config, report)
        output_paths = [item.output_path for item in report.items]

        manifest_path = service.delete_all_review_manifest_items(self.config)
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))

        self.assertEqual(payload["items"], [])
        self.assertEqual(payload["summary"]["total"], 0)
        self.assertEqual(payload["summary"]["needs_regeneration"], 0)
        self.assertTrue(all(path.exists() for path in output_paths))

    def test_regenerate_review_items_reruns_only_manual_regenerate_jobs(self) -> None:
        service = PipelineService()
        service.run(self.config, self.input_root, "SKU-001")
        report = service.audit_outputs(self.config, min_width=16, min_height=16)
        service.write_review_manifest(self.config, report)
        job_id = report.items[0].job_id
        service.update_review_manifest_status(self.config, job_id=job_id, manual_status="regenerate", note="需要重出")

        summary = service.regenerate_review_items(self.config, adapter=WorkflowAdapter(), min_width=16, min_height=16)

        self.assertEqual(summary.total, 1)
        self.assertEqual(summary.succeeded, 1)
        payload = json.loads((self.log_root / "review_manifest.json").read_text(encoding="utf-8"))
        updated = [item for item in payload["items"] if item["job_id"] == job_id][0]
        self.assertEqual(updated["manual_status"], "")
        self.assertEqual(updated["review_status"], "pending_review")
        self.assertNotIn("MANUAL_REGENERATE", updated["issues"])

    def test_regenerate_review_items_can_include_auto_failed_audit_items(self) -> None:
        service = PipelineService()
        service.run(self.config, self.input_root, "SKU-001")
        first_output = next(self.output_root.rglob("*.png"))
        first_output.unlink()
        report = service.audit_outputs(self.config, min_width=16, min_height=16)
        service.write_review_manifest(self.config, report)

        default_summary = service.regenerate_review_items(self.config, adapter=WorkflowAdapter(), min_width=16, min_height=16)
        include_summary = service.regenerate_review_items(
            self.config,
            adapter=WorkflowAdapter(),
            min_width=16,
            min_height=16,
            include_auto_failed=True,
        )

        self.assertEqual(default_summary.total, 0)
        self.assertEqual(include_summary.total, 1)
        self.assertEqual(include_summary.succeeded, 1)
        payload = json.loads((self.log_root / "review_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(payload["summary"]["needs_regeneration"], 0)

    def test_preview_review_regeneration_plan_lists_requested_items_without_running(self) -> None:
        service = PipelineService()
        service.run(self.config, self.input_root, "SKU-001")
        first_output = next(self.output_root.rglob("*.png"))
        first_output.unlink()
        report = service.audit_outputs(self.config, min_width=16, min_height=16)
        service.write_review_manifest(self.config, report)

        default_plan = service.preview_review_regeneration_plan(self.config)
        include_plan = service.preview_review_regeneration_plan(self.config, include_auto_failed=True)

        self.assertEqual(default_plan.total, 0)
        self.assertEqual(include_plan.total, 1)
        self.assertTrue(include_plan.include_auto_failed)
        self.assertEqual(include_plan.items[0].review_status, "needs_regeneration")
        self.assertIn("OUTPUT_MISSING", include_plan.items[0].issues)

    def test_review_regeneration_preview_and_run_can_limit_requested_items(self) -> None:
        service = PipelineService()
        service.run(self.config, self.input_root, "SKU-001")
        outputs = list(self.output_root.rglob("*.png"))[:2]
        for output in outputs:
            output.unlink()
        report = service.audit_outputs(self.config, min_width=16, min_height=16)
        service.write_review_manifest(self.config, report)

        plan = service.preview_review_regeneration_plan(self.config, include_auto_failed=True, max_items=1)
        summary = service.regenerate_review_items(
            self.config,
            adapter=WorkflowAdapter(),
            min_width=16,
            min_height=16,
            include_auto_failed=True,
            max_items=1,
        )

        self.assertEqual(plan.total, 1)
        self.assertEqual(summary.total, 1)
        self.assertEqual(summary.succeeded, 1)

    def test_regenerate_review_items_accepts_historical_scene_aliases(self) -> None:
        alias_scene = self.scene_root / "卧室软垫区"
        alias_scene.mkdir()
        (alias_scene / "manifest.json").write_text(
            json.dumps({"scene_id": "卧室软垫区", "label": "卧室软垫区"}, ensure_ascii=False),
            encoding="utf-8",
        )
        make_image(alias_scene / "background.png", "gray")
        service = PipelineService()
        service.run(self.config, self.input_root, "SKU-001")
        report = service.audit_outputs(self.config, min_width=16, min_height=16)
        service.write_review_manifest(self.config, report)
        manifest_path = self.log_root / "review_manifest.json"
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        original_id = payload["items"][0]["job_id"]
        payload["items"][0]["scene_id"] = "卧室"
        payload["items"][0]["view"] = "front"
        payload["items"][0]["review_status"] = "needs_regeneration"
        payload["items"][0]["issues"] = ["OUTPUT_MISSING"]
        payload["summary"] = service._review_summary(payload["items"])
        manifest_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

        summary = service.regenerate_review_items(
            self.config,
            adapter=WorkflowAdapter(),
            min_width=16,
            min_height=16,
            include_auto_failed=True,
            max_items=1,
        )

        self.assertEqual(summary.total, 1)
        self.assertEqual(summary.succeeded, 1)
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
        updated = [item for item in payload["items"] if item.get("previous_job_id") == original_id][0]
        self.assertEqual(updated["scene_id"], "卧室软垫区")
        self.assertEqual(updated["job_id"], original_id)

    def test_regenerate_review_items_can_refresh_audit_with_view_classifier(self) -> None:
        service = PipelineService()
        service.run(self.config, self.input_root, "SKU-001")
        report = service.audit_outputs(self.config, min_width=16, min_height=16)
        service.write_review_manifest(self.config, report)
        job_id = report.items[0].job_id
        service.update_review_manifest_status(self.config, job_id=job_id, manual_status="regenerate", note="需要重出")
        classifier = StubBundleClassifier({output.name: ("model", "side", 0.92) for output in self.output_root.rglob("*.png")})

        service.regenerate_review_items(
            self.config,
            adapter=WorkflowAdapter(),
            min_width=16,
            min_height=16,
            view_classifier=classifier,
        )
        payload = json.loads((self.log_root / "review_manifest.json").read_text(encoding="utf-8"))
        updated = [item for item in payload["items"] if item["job_id"] == job_id][0]

        self.assertEqual(updated["review_status"], "needs_regeneration")
        self.assertEqual(updated["detected_view"], "side")
        self.assertIn("VIEW_ANCHOR_MISMATCH", updated["issues"])

    def test_build_asset_prompt_libraries_preserves_existing_entries_and_adds_missing_assets(self) -> None:
        model_library_path = self.model_root / "模特风格解析库.json"
        model_library_path.write_text(
            json.dumps(
                {
                    "models": {
                        "dachshund-main": {
                            "positive_prompt": "人工确认的腊肠犬固定模特描述",
                            "style_constraints": "人工确认的稳定约束",
                        }
                    }
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        result = PipelineService().build_asset_prompt_libraries(self.config)
        model_payload = json.loads(model_library_path.read_text(encoding="utf-8"))
        scene_payload = json.loads((self.scene_root / "场景风格解析库.json").read_text(encoding="utf-8"))

        self.assertEqual(result.models_added, 2)
        self.assertEqual(result.scenes_added, 2)
        self.assertEqual(model_payload["models"]["dachshund-main"]["positive_prompt"], "人工确认的腊肠犬固定模特描述")
        self.assertIn("negative_prompt", model_payload["models"]["dachshund-main"])
        self.assertIn("贵宾", model_payload["models"]["poodle-main"]["positive_prompt"])
        self.assertIn("negative_prompt", model_payload["models"]["poodle-main"])
        self.assertIn("固定", model_payload["models"]["poodle-main"]["style_constraints"])
        self.assertIn("阳台绿植", scene_payload["scenes"]["阳台绿植"]["positive_prompt"])
        self.assertIn("negative_prompt", scene_payload["scenes"]["阳台绿植"])

    def test_scene_prompt_builder_removes_model_restrictions_from_notes(self) -> None:
        from pet_image_tool.scene_presets import build_scene_positive_prompt

        prompt = build_scene_positive_prompt("秋日街头", "适合腊肠狗狗模特，禁止换脸，暖色街景")

        self.assertIn("秋日街头", prompt)
        self.assertIn("暖色街景", prompt)
        self.assertNotIn("腊肠", prompt)
        self.assertNotIn("狗狗", prompt)
        self.assertNotIn("模特", prompt)
        self.assertNotIn("换脸", prompt)

    @patch.dict(os.environ, {}, clear=True)
    def test_readiness_check_reports_engine_assets_inputs_and_job_count(self) -> None:
        openai_file = self.workflow_root / "openai_missing_key.json"
        openai_file.write_text(
            json.dumps(
                {
                    "workflow_id": "openai-image",
                    "engine_mode": "openai_image_edit",
                    "views": ["front", "back", "side"],
                    "prompt_template": "{{job.product_name}}",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        config = AppConfig(
            general_rules_path=self.config.general_rules_path,
            pipeline_rules_path=self.config.pipeline_rules_path,
            product_data_path=self.config.product_data_path,
            model_library_path=self.config.model_library_path,
            scene_library_path=self.config.scene_library_path,
            output_root=self.config.output_root,
            log_root=self.config.log_root,
            workflow_template_path=openai_file,
        )

        report = PipelineService().readiness_check(config, self.input_root, "SKU-001")
        text = PipelineService.format_readiness_report(report)

        self.assertFalse(report.ready)
        self.assertEqual(report.engine_mode, "openai_image_edit")
        self.assertEqual(report.job_count, 6)
        self.assertGreaterEqual(report.model_asset_count, 3)
        self.assertGreaterEqual(report.scene_asset_count, 2)
        self.assertTrue(any(issue.code == "OPENAI_API_KEY_MISSING" for issue in report.issues))
        self.assertIn("生产就绪: 否", text)


class CountingAdapter:
    def __init__(self) -> None:
        self.calls = 0

    def run(self, job, _workflow_template_path):
        self.calls += 1
        job.output_path.parent.mkdir(parents=True, exist_ok=True)
        job.output_path.write_bytes(b"\x89PNG\r\n\x1a\nfake")
        return RenderResult(status="success", output_files=[job.output_path])


if __name__ == "__main__":
    unittest.main()
