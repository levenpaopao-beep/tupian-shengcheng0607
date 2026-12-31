import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _load_prompt_v6():
    spec = importlib.util.spec_from_file_location("prompt_v6_direct", ROOT / "pet_image_tool" / "prompt_v6.py")
    mod = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(mod)
    return mod


_p6 = _load_prompt_v6()
IMAGEGEN_PROMPT_VERSION_V6 = _p6.IMAGEGEN_PROMPT_VERSION_V6
IMAGEGEN_PROMPT_VERSION_V63 = _p6.IMAGEGEN_PROMPT_VERSION_V63
PROMPT_VERSION_LEGACY_KEY = _p6.PROMPT_VERSION_LEGACY_KEY
PROMPT_VERSION_V6_KEY = _p6.PROMPT_VERSION_V6_KEY
PROMPT_VERSION_V63_KEY = _p6.PROMPT_VERSION_V63_KEY
append_series_scale_anchor = _p6.append_series_scale_anchor
build_v6_prompt = _p6.build_v6_prompt
is_v6_prompt_version = _p6.is_v6_prompt_version
normalize_prompt_version = _p6.normalize_prompt_version
prompt_version_label = _p6.prompt_version_label


def _sample_job(
    *,
    view: str = "back",
    product_name: str = "云朵球球帽衫-绿白条",
    model_breed: str = "约克夏",
    model_label: str = "约克夏",
    model_species: str = "dog",
    scene_id: str = "胡娟-居家",
):
    return SimpleNamespace(
        job_id=f"job-test-{view}",
        product_id="P-001",
        product_name=product_name,
        category="卫衣",
        subcategory="卫衣",
        scene_id=scene_id,
        model_id=model_label,
        model_species=model_species,
        model_breed=model_breed,
        view=view,
        output_path=f"/tmp/fake/out-{view}.jpg",
        input_images={
            "model_front": "/tmp/fake/model_front.jpg",
            "model_side": "/tmp/fake/model_side.jpg",
            "model_back": "/tmp/fake/model_back.jpg",
        },
        locked_params={
            "model_label": model_label,
            "model_view_reference": "/tmp/fake/model_view.png",
            "model_side_reference": "/tmp/fake/model_side.png",
            "scene_background": "/tmp/fake/scene.png",
            "scene_positive_prompt": "暖光客厅背景，柔和自然窗光，原木地板与编织地毯",
            "scene_negative_prompt": "cluttered background, harsh flash",
            "model_positive_prompt": "",
            "rule_focus": "秋冬卫衣",
            "rule_constraints": "保留实拍褶皱",
            "rule_light": "柔和自然窗光",
            "rule_elements": "编织地毯",
            "rule_visual_style": "自然实拍",
            "style": "简约",
        },
    )


class PromptV6Tests(unittest.TestCase):
    def test_version_normalization_defaults_to_legacy(self):
        self.assertEqual(normalize_prompt_version(None), PROMPT_VERSION_LEGACY_KEY)
        self.assertEqual(normalize_prompt_version(""), PROMPT_VERSION_LEGACY_KEY)
        self.assertEqual(normalize_prompt_version("unknown"), PROMPT_VERSION_LEGACY_KEY)
        self.assertEqual(normalize_prompt_version("v5.1.5"), PROMPT_VERSION_LEGACY_KEY)
        self.assertEqual(normalize_prompt_version("v6.0"), PROMPT_VERSION_V6_KEY)
        self.assertEqual(normalize_prompt_version("v6.3"), PROMPT_VERSION_V63_KEY)
        self.assertEqual(normalize_prompt_version(IMAGEGEN_PROMPT_VERSION_V6), PROMPT_VERSION_V6_KEY)
        self.assertEqual(normalize_prompt_version(IMAGEGEN_PROMPT_VERSION_V63), PROMPT_VERSION_V63_KEY)
        self.assertTrue(is_v6_prompt_version(IMAGEGEN_PROMPT_VERSION_V6))
        self.assertTrue(is_v6_prompt_version(IMAGEGEN_PROMPT_VERSION_V63))
        self.assertFalse(is_v6_prompt_version("worn-pose-fur-boundary-v5.1.5-20261009"))
        self.assertEqual(prompt_version_label(IMAGEGEN_PROMPT_VERSION_V6), "v6.0")
        self.assertEqual(prompt_version_label(IMAGEGEN_PROMPT_VERSION_V63), "v6.3")
        self.assertEqual(prompt_version_label("worn-pose-fur-boundary-v5.1.5-20261009"), "v5.1.5")

    def test_v6_preserves_legacy_garment_guards_and_adds_natural_hood_protection(self):
        job = _sample_job(view="front")
        refs = [
            {"role": "fixed_model_view", "path": "/tmp/fake/model.png"},
            {"role": "current_worn_reference", "path": "/tmp/fake/worn.jpg"},
            {"role": "scene_background", "path": "/tmp/fake/scene.png"},
        ]
        legacy = "Use case: product-mockup\n[1. TASK AND OUTPUT]\nPreserve genuine garment fleece."
        prompt = build_v6_prompt(job, refs, legacy_prompt=legacy)
        self.assertNotIn("Use case: product-mockup", prompt)
        self.assertIn("[5b. NATURAL REALISM, MULTI-PART GARMENT & SERIES SCALE]", prompt)
        self.assertIn("NEVER delete a hood or fleece collar", prompt)
        self.assertIn("NEVER replace a sherpa/fleece hood's material", prompt)
        self.assertIn("Preserve genuine garment fleece.", prompt)
        # 不再写死某一款的白色羊羔绒帽/条纹针织描述
        self.assertNotIn("white sherpa", prompt)
        self.assertNotIn("striped", prompt)
        self.assertIn("add none that Image 2 does not show", prompt)

        anchored = append_series_scale_anchor(
            prompt,
            anchor_image_index=4,
            anchor_view="front",
            garment_image_index=2,
            target_view="side",
        )
        self.assertIn("[8. SERIES SCALE, CAMERA & LIGHTING RULER — Image 4]", anchored)
        self.assertIn("CRITICAL ANGLE SEPARATION (TRUE SIDE PROFILE)", anchored)
        self.assertIn("Visual pet size lock", anchored)
        self.assertIn("Image 4 has zero authority over the garment", anchored)
        self.assertIn("only permitted exception", anchored)
        self.assertNotIn("garment-material ruler", anchored)
        self.assertNotIn("garment materials/colors of Image 4", anchored)
        self.assertNotIn("eye-level height", anchored)

    def test_service_dual_version_dispatch_and_series_anchor_chaining(self):
        if sys.version_info < (3, 10):
            self.skipTest("Full service/web_app import requires Python 3.10+ (dataclass slots=True)")
        from pet_image_tool.service import IMAGEGEN_PROMPT_VERSION, PipelineService
        from pet_image_tool.web_app import _generation_fingerprints

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            worn_f = tmp_dir / "model_front.jpg"
            worn_s = tmp_dir / "model_side.jpg"
            worn_b = tmp_dir / "model_back.jpg"
            model_img = tmp_dir / "model.png"
            scene_img = tmp_dir / "scene.png"
            for p in (worn_f, worn_s, worn_b, model_img, scene_img):
                p.write_bytes(b"fake")

            rows = []
            for view, worn_path in [("front", worn_f), ("side", worn_s), ("back", worn_b)]:
                job = _sample_job(view=view)
                job.output_path = str(tmp_dir / f"out_{view}.jpg")
                job.input_images = {"model_front": str(worn_f), "model_side": str(worn_s), "model_back": str(worn_b)}
                job.locked_params["model_view_reference"] = str(model_img)
                job.locked_params["scene_background"] = str(scene_img)
                rows.append(PipelineService._imagegen_job_package_item(job, tmp_dir, prompt_version="v6.3"))

            pkg = tmp_dir / "pkg_v6.jsonl"
            pkg.write_text("\n".join(json.dumps(r, ensure_ascii=False) for r in rows) + "\n", encoding="utf-8")

            calls = []

            def fake_generate(cfg, *, prompt, reference_images, output_path):
                calls.append({"output": output_path.name, "refs": [p.name for p in reference_images], "prompt": prompt})
                output_path.write_bytes(b"generated")
                return SimpleNamespace(output_path=output_path, request_id="req-1", generated_images=1, usage={})

            svc = PipelineService()
            with patch("pet_image_tool.service.generate_ark_image", side_effect=fake_generate):
                res = svc.generate_ark_images_from_package(
                    config=None,
                    package_path=pkg,
                    model="doubao-seedream-5-5-261028",
                    api_key="test-key-123456",
                    provider="ark",
                )

            self.assertEqual(res["generated"], 3)
            self.assertEqual(calls[0]["output"], "out_front.jpg")
            self.assertEqual(len(calls[0]["refs"]), 3)
            self.assertNotIn("SERIES SCALE, CAMERA & LIGHTING RULER", calls[0]["prompt"])

            for follower in calls[1:]:
                self.assertEqual(len(follower["refs"]), 4)
                self.assertEqual(follower["refs"][-1], "out_front.jpg")
                self.assertIn("[8. SERIES SCALE, CAMERA & LIGHTING RULER — Image 4]", follower["prompt"])

            # Verify legacy v5.1.5 fingerprint stays distinct from v6.0
            legacy_job = _sample_job(view="front")
            legacy_job.input_images = {"model_front": str(worn_f)}
            legacy_job.locked_params["model_view_reference"] = str(model_img)
            legacy_job.locked_params["scene_background"] = str(scene_img)
            legacy_item = PipelineService._imagegen_job_package_item(legacy_job, tmp_dir)
            self.assertEqual(legacy_item["prompt_version"], IMAGEGEN_PROMPT_VERSION)
            pkg_legacy = tmp_dir / "pkg_v5.jsonl"
            pkg_legacy.write_text(json.dumps(legacy_item, ensure_ascii=False) + "\n", encoding="utf-8")
            self.assertNotEqual(_generation_fingerprints(pkg_legacy), _generation_fingerprints(pkg))

    def test_cavalier_king_charles_body_profile_and_five_pose_preset(self):
        from PIL import Image
        from pet_image_tool.model_body_profiles import model_body_profile_prompt
        from pet_image_tool.model_presets import ModelPresetStore

        front_rule = model_body_profile_prompt("查理王小猎犬", "查理王小猎犬", "front")
        back_rule = model_body_profile_prompt("查理王小猎犬", "查理王小猎犬", "back")
        self.assertIn("专属体型锁定（查理王小猎犬）", front_rule)
        self.assertNotIn("背面专属：", front_rule)
        self.assertIn("专属体型锁定（查理王小猎犬）", back_rule)
        self.assertIn("背面专属：", back_rule)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            pose_files = {}
            for key in ("standing_front", "standing_side", "sitting_front", "sitting_side", "sitting_back"):
                p = tmp_dir / f"{key}.png"
                Image.new("RGB", (64, 64), (255, 255, 255)).save(p)
                pose_files[key] = p

            store = ModelPresetStore()
            model_root = tmp_dir / "models"
            preset = store.save(
                model_root=model_root,
                model_name="查理王小猎犬",
                species="dog",
                breed="查理王小猎犬",
                note="布伦海姆红白花",
                reference_image=pose_files["standing_front"],
                standing_front_image=pose_files["standing_front"],
                standing_side_image=pose_files["standing_side"],
                sitting_front_image=pose_files["sitting_front"],
                sitting_side_image=pose_files["sitting_side"],
                sitting_back_image=pose_files["sitting_back"],
                overwrite=True,
            )
            self.assertEqual(preset.model_id, "查理王小猎犬")
            loaded = store.load_all(model_root)
            self.assertEqual(len(loaded), 1)
            item = loaded[0]
            self.assertEqual(item.model_id, "查理王小猎犬")
            self.assertEqual(item.breed, "查理王小猎犬")
            self.assertEqual(item.species, "dog")
            self.assertTrue(item.thumbnail_image.exists())
            for view_key in ("standing_front", "standing_side", "sitting_front", "sitting_side", "sitting_back", "front", "side", "back"):
                self.assertIn(view_key, item.view_images or {})
                self.assertTrue(item.view_images[view_key].exists())

    def test_prompt_conflict_fixes_20261231(self):
        """审查报告第 1/4/5/6 条：姿势控制权不再互相打架。"""
        if sys.version_info < (3, 10):
            self.skipTest("Full service import requires Python 3.10+")
        from pet_image_tool.model_presets import (
            LEGACY_MODEL_POSE_ANCHOR_SENTENCE,
            build_model_positive_prompt,
        )
        from pet_image_tool.service import PipelineService
        from pet_image_tool.web_app import _generation_fingerprints

        legacy_model_prompt = (
            "查理王小猎犬，固定狗狗模特，品种：查理王小猎犬，专属模特锚点已提供：站立正面、坐姿背面"
            + LEGACY_MODEL_POSE_ANCHOR_SENTENCE
            + "，保持五官一致"
        )
        new_model_prompt = build_model_positive_prompt(
            "查理王小猎犬", "dog", "查理王小猎犬", "", view_images={"standing_front": "a.png", "sitting_back": "b.png"}
        )
        self.assertNotIn("站坐姿态", new_model_prompt)
        self.assertIn("姿势、朝向和拍摄角度一律跟随同视角穿着原图", new_model_prompt)

        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            paths = {}
            for name in ("model", "scene", "wf", "ws", "wb"):
                paths[name] = tmp_dir / f"{name}.png"
                paths[name].write_bytes(b"fake")
            for view in ("front", "side", "back"):
                job = _sample_job(view=view, model_breed="查理王小猎犬", model_label="查理王小猎犬")
                job.input_images = {"model_front": str(paths["wf"]), "model_side": str(paths["ws"]), "model_back": str(paths["wb"])}
                job.locked_params["model_view_reference"] = str(paths["model"])
                job.locked_params["scene_background"] = str(paths["scene"])
                job.locked_params["model_positive_prompt"] = legacy_model_prompt
                for version in ("v5.1.5", "v6.0", "v6.3"):
                    pkg_item = PipelineService._imagegen_job_package_item(job, tmp_dir, prompt_version=version)
                    prompt = pkg_item["prompt"]
                    if version == "v6.3":
                        # 1. 已入库模特的旧句也会被替换，不再要求模特图锁定站坐姿态
                        self.assertNotIn("站坐姿态", prompt)
                        # 4. 有明确的让步顺序，且位于参考图优先级段
                        self.assertIn("Conflict resolution when the references cannot all be satisfied", prompt)
                        self.assertLess(prompt.index("Conflict resolution"), prompt.index("[4. GARMENT FIDELITY]"))
                        # 6. 视角规则不再用排他的 only
                        self.assertNotIn("Use current_worn_reference only for", prompt)
                        # 5. 构图偏好段不再置顶，放在第 5 段之后、第 6 段之前
                        self.assertTrue(prompt.startswith("[1. TASK AND OUTPUT]"))
                        self.assertLess(prompt.index("[5. TARGET PET AND POSE]"), prompt.index("[5b. NATURAL REALISM"))
                        self.assertLess(prompt.index("[5b. NATURAL REALISM"), prompt.index("[6. SCENE, LIGHTING AND COMPOSITION]"))
                        self.assertNotIn("occupying a consistent ~55%-65%", prompt)
                    elif version == "v6.0":
                        # v6.0 保留原版置顶布局，供 A/B 对比
                        self.assertTrue(prompt.startswith("[0. NATURAL REALISM, MULTI-PART GARMENT & SERIES SCALE ANCHOR]"))
                        self.assertIn("Use current_worn_reference only for", prompt)
                    else:
                        # v5.1.5 保留纯原版
                        self.assertTrue(prompt.startswith("Use case: product-mockup"))
                        self.assertIn("Use current_worn_reference only for", prompt)

            # 同一任务 3 个版本的防重指纹必须互不相同，A/B 对比不会被防重拦截
            fp_v5 = _generation_fingerprints(
                tmp_dir / "fp_v5.jsonl"
                if False
                else (lambda p: (p.write_text(json.dumps(PipelineService._imagegen_job_package_item(job, tmp_dir, prompt_version="v5.1.5"), ensure_ascii=False) + "\n", encoding="utf-8"), p)[1])(tmp_dir / "fp_v5.jsonl")
            )
            fp_v6 = _generation_fingerprints(
                (lambda p: (p.write_text(json.dumps(PipelineService._imagegen_job_package_item(job, tmp_dir, prompt_version="v6.0"), ensure_ascii=False) + "\n", encoding="utf-8"), p)[1])(tmp_dir / "fp_v6.jsonl")
            )
            fp_v63 = _generation_fingerprints(
                (lambda p: (p.write_text(json.dumps(PipelineService._imagegen_job_package_item(job, tmp_dir, prompt_version="v6.3"), ensure_ascii=False) + "\n", encoding="utf-8"), p)[1])(tmp_dir / "fp_v63.jsonl")
            )
            self.assertEqual(len({tuple(fp_v5), tuple(fp_v6), tuple(fp_v63)}), 3)


if __name__ == "__main__":
    unittest.main()
