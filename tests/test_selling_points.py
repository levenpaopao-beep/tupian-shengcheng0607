from __future__ import annotations

import base64
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
import zipfile

from http.server import ThreadingHTTPServer
from PIL import Image

from pet_image_tool.ark_image import ArkImageResult
from pet_image_tool.models import AppConfig
from pet_image_tool.selling_points import (
    SELLING_POINT_ASPECT_RATIOS,
    SELLING_POINT_STYLE_PRESETS,
    build_ark_infographic_prompt,
    parse_chinese_selling_points,
    render_selling_point_precise,
    translate_selling_points,
)
from pet_image_tool.web_app import WebAppState, _make_handler


def _sample_jpeg_data_url(size: tuple[int, int] = (768, 1024)) -> str:
    im = Image.new("RGB", size, (238, 224, 206))
    buf = BytesIO()
    im.save(buf, format="JPEG", quality=90)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def _sample_jpeg_file(path: Path, size: tuple[int, int] = (768, 1024)) -> Path:
    im = Image.new("RGB", size, (238, 224, 206))
    im.save(path, format="JPEG", quality=90)
    return path


class SellingPointsUnitTests(unittest.TestCase):
    def test_parse_chinese_multiline_copy(self) -> None:
        parsed = parse_chinese_selling_points(
            raw_text="豹纹外套\n舒适保暖\n羊羔绒材质 柔软亲肤\n狗狗猫咪通用\n零下也可以穿"
        )
        self.assertEqual(parsed["title"], "豹纹外套")
        self.assertEqual(parsed["subtitle"], "舒适保暖")
        self.assertEqual(parsed["bullets"], ["羊羔绒材质 柔软亲肤", "狗狗猫咪通用", "零下也可以穿"])

    def test_translate_defaults_to_deepseek_for_en_es_ru(self) -> None:
        mock_json = {
            "ru": {
                "title": "ЛЕОПАРДОВАЯ КУРТКА",
                "subtitle": "КОМФОРТ И ТЕПЛО",
                "bullets": ["Мягкий мех «барашек»", "Для собак и кошек", "Тепло даже в минус"],
            },
            "en": {
                "title": "LEOPARD FLEECE JACKET",
                "subtitle": "COZY & WARM",
                "bullets": ["Soft sherpa fleece", "For dogs & cats", "Warm in sub-zero cold"],
            },
            "es": {
                "title": "CHAQUETA LEOPARDO",
                "subtitle": "CÓMODA Y CÁLIDA",
                "bullets": ["Borreguito suave", "Para perros y gatos", "Abrigo bajo cero"],
            },
        }
        captured: dict = {}

        def fake_chat(**kwargs):
            captured.update(kwargs)
            return mock_json

        with patch.dict("os.environ", {"DEEPSEEK_API_KEY": "sk-test-deepseek"}, clear=False):
            with patch("pet_image_tool.selling_points._call_chat_completion_json", side_effect=fake_chat):
                res = translate_selling_points(
                    source=parse_chinese_selling_points(raw_text="豹纹外套\n舒适保暖\n羊羔绒材质 柔软亲肤"),
                    target_languages=["ru", "en", "es"],
                )

        self.assertEqual(res["provider"], "deepseek")
        self.assertEqual(res["model"], "deepseek-chat")
        self.assertIn("api.deepseek.com", captured["url"])
        self.assertEqual(set(res["translations"].keys()), {"ru", "en", "es"})
        self.assertEqual(res["translations"]["ru"]["title"], "ЛЕОПАРДОВАЯ КУРТКА")
        self.assertEqual(res["translations"]["es"]["subtitle"], "CÓMODA Y CÁLIDA")

    def test_ark_prompt_locks_subject_and_ozon_safe_zones(self) -> None:
        prompt = build_ark_infographic_prompt(
            lang_code="ru",
            copy_data={
                "title": "ЛЕОПАРДОВАЯ КУРТКА",
                "subtitle": "КОМФОРТ И ТЕПЛО",
                "bullets": ["Для собак и кошек", "Тепло даже в минус"],
            },
            style_id="quiet_luxury",
            aspect_ratio="3:4",
        )
        self.assertIn("STRICT SUBJECT LOCK", prompt)
        self.assertIn("OZON SAFE ZONES", prompt)
        self.assertIn("ЛЕОПАРДОВАЯ КУРТКА", prompt)
        self.assertIn("Тепло даже в минус", prompt)
        self.assertIn("3:4", prompt)

    def test_precise_renderer_supports_all_ratios_and_styles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = _sample_jpeg_file(root / "src.jpg")
            copy_data = {
                "title": "ЛЕОПАРДОВАЯ КУРТКА",
                "subtitle": "КОМФОРТ И ТЕПЛО",
                "bullets": ["Мягкий мех «барашек»", "Для собак и кошек", "Тепло даже в минус"],
            }
            for ratio, cfg in SELLING_POINT_ASPECT_RATIOS.items():
                out = render_selling_point_precise(
                    source_path=src,
                    output_path=root / f"out_{ratio.replace(':', 'x')}.jpg",
                    copy_data=copy_data,
                    style_id="ozon_card",
                    aspect_ratio=ratio,
                )
                with Image.open(out) as im:
                    self.assertEqual(im.size, cfg["precise_size"])

            for preset in SELLING_POINT_STYLE_PRESETS:
                out = render_selling_point_precise(
                    source_path=src,
                    output_path=root / f"style_{preset['id']}.jpg",
                    copy_data=copy_data,
                    style_id=preset["id"],
                    aspect_ratio="3:4",
                )
                self.assertTrue(out.is_file())


class SellingPointsWebApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        repo_root = Path(__file__).resolve().parents[1]
        for sub in ("products", "models", "scenes", "output", "logs"):
            (root / sub).mkdir(parents=True, exist_ok=True)
        cfg = AppConfig(
            general_rules_path=repo_root / "tests" / "fixtures" / "rules" / "general.md",
            pipeline_rules_path=repo_root / "tests" / "fixtures" / "rules" / "pipeline.md",
            product_data_path=root / "products",
            model_library_path=root / "models",
            scene_library_path=root / "scenes",
            output_root=root / "output",
            log_root=root / "logs",
            workflow_template_path=repo_root / "workflows" / "openai_image_edit_pet_scene.json",
            prompt_template_path=repo_root / "全局Prompt模板.md",
            anchor_rules_path=repo_root / "正反面锚定标准.md",
        )
        state = WebAppState(config=cfg)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state))
        self.base_url = f"http://127.0.0.1:{self.server.server_port}"
        import threading
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.tmp.cleanup()

    def _get(self, path: str) -> tuple[int, bytes, str]:
        with urllib.request.urlopen(f"{self.base_url}{path}") as resp:
            return resp.status, resp.read(), resp.headers.get("Content-Type", "")

    def _post_json(self, path: str, payload: dict) -> tuple[int, dict]:
        req = urllib.request.Request(
            f"{self.base_url}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def test_config_translate_generate_both_modes_and_zip_download(self) -> None:
        # 1. HTML includes selling points tab & assets
        status, html_bytes, _ = self._get("/")
        self.assertEqual(status, 200)
        html = html_bytes.decode("utf-8")
        self.assertIn('data-tab="sellingPointsPage"', html)
        self.assertIn("selling-points.js", html)

        # 2. Config endpoint
        with patch.dict("os.environ", {"DEEPSEEK_API_KEY": "sk-test-ds", "ARK_API_KEY": "ark-test-key"}, clear=False):
            status, cfg_bytes, _ = self._get("/api/selling-points/config")
            self.assertEqual(status, 200)
            cfg = json.loads(cfg_bytes.decode("utf-8"))
            self.assertTrue(cfg["ok"])
            self.assertEqual(cfg["default_llm"], "deepseek")
            self.assertEqual(cfg["default_render_mode"], "ark")
            self.assertEqual([l["code"] for l in cfg["languages"]], ["ru", "en", "es"])
            self.assertEqual([r["ratio"] for r in cfg["aspect_ratios"]], ["3:4", "1:1", "4:3"])
            self.assertEqual(len(cfg["style_presets"]), 5)

            # 3. Translate endpoint (mocked DeepSeek)
            mock_tr = {
                "ru": {"title": "ЛЕОПАРДОВАЯ КУРТКА", "subtitle": "КОМФОРТ И ТЕПЛО", "bullets": ["Для собак и кошек"]},
                "en": {"title": "LEOPARD JACKET", "subtitle": "COZY & WARM", "bullets": ["For dogs & cats"]},
                "es": {"title": "CHAQUETA LEOPARDO", "subtitle": "CÓMODA Y CÁLIDA", "bullets": ["Para perros y gatos"]},
            }
            with patch("pet_image_tool.selling_points._call_chat_completion_json", return_value=mock_tr):
                status, tr_res = self._post_json(
                    "/api/selling-points/translate",
                    {"rawText": "豹纹外套\n舒适保暖\n狗狗猫咪通用", "languages": ["ru", "en", "es"]},
                )
            self.assertEqual(status, 200)
            self.assertEqual(tr_res["provider"], "deepseek")
            self.assertEqual(set(tr_res["translations"].keys()), {"ru", "en", "es"})

            # 4. Generate via Ark (default mode, mocked Ark call)
            def fake_ark(config, prompt, refs, output_path):
                w, h = [int(x) for x in config.size.split("x")]
                Image.new("RGB", (w, h), (220, 210, 195)).save(output_path, format="JPEG")
                return ArkImageResult(output_path=output_path, request_id="req-mock-1", generated_images=1)

            with patch("pet_image_tool.selling_points.generate_ark_image", side_effect=fake_ark):
                status, gen_res = self._post_json(
                    "/api/selling-points/generate",
                    {
                        "sourceImageData": _sample_jpeg_data_url(),
                        "sourceFilename": "leopard.jpg",
                        "rawText": "豹纹外套\n舒适保暖\n狗狗猫咪通用",
                        "translations": mock_tr,
                        "languages": ["ru", "en", "es"],
                        "aspectRatio": "3:4",
                        "styleId": "editorial",
                        "renderMode": "ark",
                    },
                )
            self.assertEqual(status, 200)
            task = gen_res["task"]
            self.assertEqual(task["render_mode"], "ark")
            self.assertEqual(len(task["outputs"]), 3)
            self.assertEqual(task["outputs"][0]["width"], 1728)
            self.assertEqual(task["outputs"][0]["height"], 2304)

            # 5. Fetch generated image & ZIP bundle
            img_status, img_bytes, img_ct = self._get(task["outputs"][0]["url"])
            self.assertEqual(img_status, 200)
            self.assertIn("image/", img_ct)
            self.assertGreater(len(img_bytes), 100)

            zip_status, zip_bytes, zip_ct = self._get(task["zip_url"])
            self.assertEqual(zip_status, 200)
            self.assertEqual(zip_ct, "application/zip")
            with zipfile.ZipFile(BytesIO(zip_bytes)) as zf:
                self.assertEqual(len(zf.namelist()), 3)

            # 6. Generate via Precise mode (1:1)
            status, prec_res = self._post_json(
                "/api/selling-points/generate",
                {
                    "sourceImageData": _sample_jpeg_data_url(),
                    "sourceFilename": "leopard.jpg",
                    "rawText": "豹纹外套\n舒适保暖\n狗狗猫咪通用",
                    "translations": mock_tr,
                    "languages": ["ru"],
                    "aspectRatio": "1:1",
                    "styleId": "quiet_luxury",
                    "renderMode": "precise",
                },
            )
            self.assertEqual(status, 200)
            self.assertEqual(prec_res["task"]["outputs"][0]["width"], 1600)
            self.assertEqual(prec_res["task"]["outputs"][0]["height"], 1600)

            # 7. Delete task
            del_status, del_res = self._post_json("/api/selling-points/delete", {"taskId": task["task_id"]})
            self.assertEqual(del_status, 200)
            self.assertTrue(del_res["ok"])


if __name__ == "__main__":
    unittest.main()
