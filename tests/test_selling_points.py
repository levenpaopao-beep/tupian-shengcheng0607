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
    analyze_subject_crowding,
    build_ark_infographic_prompt,
    build_ark_outpaint_prompt,
    detect_solid_margin_violation,
    normalize_render_mode,
    normalize_style_id,
    parse_chinese_selling_points,
    render_selling_point_precise,
    translate_selling_points,
)
from pet_image_tool.selling_points_html import (
    build_selling_point_html,
    render_selling_point_html,
    size_badge_label,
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
        self.assertIn("FULL-BLEED EDGE-TO-EDGE", prompt)
        self.assertIn("STRICT SUBJECT LOCK", prompt)
        self.assertIn("MOBILE READABILITY", prompt)
        self.assertIn("ЛЕОПАРДОВАЯ КУРТКА", prompt)
        self.assertIn("Тепло даже в минус", prompt)
        self.assertIn("3:4", prompt)

    def test_detect_solid_margin_violation_catches_white_side_bars(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Full-bleed non-white image passes
            full_path = root / "full.jpg"
            Image.new("RGB", (1200, 1600), (196, 175, 152)).save(full_path, format="JPEG")
            self.assertEqual(detect_solid_margin_violation(full_path), "")

            # Image with 271px white side borders (like today's Ark bug) is caught
            bordered_path = root / "bordered.jpg"
            im = Image.new("RGB", (1728, 2304), (255, 255, 255))
            inner = Image.new("RGB", (1186, 2304), (180, 150, 130))
            im.paste(inner, (271, 0))
            im.save(bordered_path, format="JPEG")
            msg = detect_solid_margin_violation(bordered_path)
            self.assertIn("留边", msg)

    def test_legacy_style_ids_and_default_render_mode(self) -> None:
        self.assertEqual(normalize_render_mode(""), "ark")
        self.assertEqual(normalize_render_mode("hybrid"), "hybrid")
        self.assertEqual(normalize_style_id(""), "ozon_right_clean")
        self.assertEqual(normalize_style_id("ozon_card"), "ozon_right_clean")
        self.assertEqual(normalize_style_id("warm_lifestyle"), "ozon_cream_cute")
        self.assertEqual(normalize_style_id("detail_focus"), "ozon_outdoor_pro")
        self.assertEqual(normalize_style_id("quiet_luxury"), "editorial")
        outpaint_prompt = build_ark_outpaint_prompt(aspect_ratio="3:4", layout_side="right")
        self.assertIn("STRICT SUBJECT LOCK", outpaint_prompt)
        self.assertIn("Do NOT render any text", outpaint_prompt)

    def test_analyze_subject_crowding_detects_top_and_side_subject(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            # Clean background image -> not crowded
            clean = root / "clean.jpg"
            Image.new("RGB", (600, 800), (242, 236, 228)).save(clean, format="JPEG")
            res_clean = analyze_subject_crowding(clean, layout_side="right")
            self.assertFalse(res_clean["crowded"])
            self.assertEqual(res_clean["scale_factor"], 1.0)

            # Dark subject filling top & right -> crowded
            crowded = root / "crowded.jpg"
            im = Image.new("RGB", (600, 800), (242, 236, 228))
            fg = Image.new("RGB", (460, 720), (80, 50, 90))
            im.paste(fg, (140, 20))
            im.save(crowded, format="JPEG")
            res_crowded = analyze_subject_crowding(crowded, layout_side="right")
            self.assertTrue(res_crowded["crowded"])
            self.assertLess(res_crowded["scale_factor"], 1.0)

    def test_precise_renderer_supports_all_ratios_and_styles(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = _sample_jpeg_file(root / "src.jpg")
            copy_data = {
                "title": "ЛЕОПАРДОВАЯ КУРТКА",
                "subtitle": "КОМФОРТ И ТЕПЛО",
                "bullets": ["Мягкий мех «барашек»", "Для собак и кошек", "Тепло даже в минус"],
                "badge_size": "XS-XL",
                "badge_highlight": "До -20°",
            }
            for ratio, cfg in SELLING_POINT_ASPECT_RATIOS.items():
                out = render_selling_point_precise(
                    source_path=src,
                    output_path=root / f"out_{ratio.replace(':', 'x')}.jpg",
                    copy_data=copy_data,
                    style_id="ozon_right_clean",
                    aspect_ratio=ratio,
                )
                with Image.open(out) as im:
                    self.assertEqual(im.size, cfg["precise_size"])
                    self.assertEqual(detect_solid_margin_violation(out), "")

            for preset in SELLING_POINT_STYLE_PRESETS:
                out = render_selling_point_precise(
                    source_path=src,
                    output_path=root / f"style_{preset['id']}.jpg",
                    copy_data=copy_data,
                    style_id=preset["id"],
                    aspect_ratio="3:4",
                )
                self.assertTrue(out.is_file())

    def test_selling_points_html_localized_size_labels_and_render(self) -> None:
        self.assertEqual(size_badge_label("ru", "colon"), "РАЗМЕР:")
        self.assertEqual(size_badge_label("en", "colon"), "SIZE:")
        self.assertEqual(size_badge_label("es", "colon"), "TALLA:")
        self.assertEqual(size_badge_label("en", "plural"), "Sizes")
        self.assertEqual(size_badge_label("es", "plural"), "Tallas")
        self.assertEqual(size_badge_label("en", "upper_plural"), "SIZES")
        self.assertEqual(size_badge_label("es", "upper_plural"), "TALLAS")

        copy_en = {
            "title": "COZY FLEECE JACKET",
            "subtitle": "WARM & SOFT",
            "bullets": ["Soft sherpa", "For dogs & cats", "Easy fit"],
            "badge_size": "XS-XL",
            "badge_highlight": "WARM -20C",
        }
        for style_id, expected_lbl, forbidden_lbl in (
            ("ozon_cream_cute", "SIZE:", "РАЗМЕР:"),
            ("ozon_winter_badge", "Sizes", "Размеры"),
            ("ozon_outdoor_pro", "SIZES XS-XL", "РАЗМЕРЫ"),
        ):
            html = build_selling_point_html(
                bg_data_url="data:image/jpeg;base64,AA==",
                width=900,
                height=1200,
                style_id=style_id,
                copy_data=copy_en,
                lang_code="en",
            )
            self.assertIn("<!doctype html>", html)
            self.assertIn(expected_lbl, html)
            self.assertNotIn(forbidden_lbl, html)

        html_es = build_selling_point_html(
            bg_data_url="data:image/jpeg;base64,AA==",
            width=900,
            height=1200,
            style_id="ozon_winter_badge",
            copy_data={**copy_en, "title": "ABRIGO CALIDO"},
            lang_code="es",
        )
        self.assertIn("Tallas", html_es)
        self.assertNotIn("Размеры", html_es)

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            src = _sample_jpeg_file(root / "src.jpg")
            out = root / "out.jpg"
            with patch("pet_image_tool.selling_points_html.find_headless_browser", return_value=""):
                self.assertFalse(
                    render_selling_point_html(
                        source_path=src,
                        output_path=out,
                        copy_data=copy_en,
                        style_id="ozon_right_clean",
                        width=900,
                        height=1200,
                        lang_code="en",
                    )
                )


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
        self.assertNotIn("AI扩图+大字", html)
        self.assertNotIn("免费排版", html)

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
            self.assertTrue(cfg["style_presets"][0]["sample_cn"])
            self.assertIn("ru", cfg["style_presets"][0]["sample_translations"])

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
            self.assertEqual(task["outputs"][0]["width"], 1392)
            self.assertEqual(task["outputs"][0]["height"], 1856)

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

            # 6.5 Generate via Hybrid mode (3 languages, Ark outpaint called ONLY ONCE)
            hybrid_calls = []

            def fake_hybrid_ark(config, prompt, refs, output_path):
                hybrid_calls.append(config.size)
                w, h = [int(x) for x in config.size.split("x")]
                Image.new("RGB", (w, h), (226, 218, 208)).save(output_path, format="JPEG")
                return ArkImageResult(output_path=output_path, request_id="req-hybrid-1", generated_images=1)

            with patch("pet_image_tool.selling_points.generate_ark_image", side_effect=fake_hybrid_ark):
                status, hyb_res = self._post_json(
                    "/api/selling-points/generate",
                    {
                        "sourceImageData": _sample_jpeg_data_url(),
                        "sourceFilename": "leopard.jpg",
                        "rawText": "豹纹外套\n舒适保暖\n狗狗猫咪通用",
                        "translations": mock_tr,
                        "languages": ["ru", "en", "es"],
                        "aspectRatio": "3:4",
                        "styleId": "ozon_right_clean",
                        "renderMode": "hybrid",
                    },
                )
            self.assertEqual(status, 200)
            self.assertEqual(len(hybrid_calls), 1)
            self.assertEqual(hybrid_calls[0], "1392x1856")
            self.assertEqual(hyb_res["task"]["render_mode"], "hybrid")
            self.assertEqual(len(hyb_res["task"]["outputs"]), 3)
            self.assertEqual(hyb_res["task"]["outputs"][0]["width"], 1200)
            self.assertEqual(hyb_res["task"]["outputs"][0]["height"], 1600)

            # 7. Delete task
            del_status, del_res = self._post_json("/api/selling-points/delete", {"taskId": task["task_id"]})
            self.assertEqual(del_status, 200)
            self.assertTrue(del_res["ok"])


class SellingPointsBillingAndIsolationTests(unittest.TestCase):
    def _build_state(self, root: Path):
        from pet_image_tool.models import AppConfig
        from pet_image_tool.web_app import WebAppState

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
        return WebAppState(config=cfg)

    def _http_get_json(self, url: str, cookie: str = "") -> tuple[int, dict]:
        headers = {"Cookie": cookie} if cookie else {}
        req = urllib.request.Request(url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=10) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))

    def _http_post_json(self, url: str, payload: dict, cookie: str = "") -> tuple[int, dict]:
        headers = {"Content-Type": "application/json"}
        if cookie:
            headers["Cookie"] = cookie
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_selling_points_actual_charge_billing_rules(self) -> None:
        from datetime import datetime
        from pet_image_tool.ark_image import ArkImageRequestError, ArkImageResult
        from pet_image_tool.selling_points import (
            generate_selling_point_task,
            read_selling_point_billing_events,
        )
        from pet_image_tool.web_app import _make_handler, _platform_store

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = self._build_state(root)
            _platform_store(state)  # initialize local store (empty users -> local mode)
            server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state))
            base_url = f"http://127.0.0.1:{server.server_port}"
            import threading

            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                user = {"id": 1, "username": "leven", "role": "admin"}
                tr = {"ru": {"title": "Комбинезон", "subtitle": "Тёплый", "bullets": ["Мягкий"]}}
                src_data = _sample_jpeg_data_url()

                # 1. Ark mode success -> 1392x1856 (<=2.61M px): 5 input + 13 output = 18 cents (9折 = 16 cents)
                def fake_ark_ok(config, prompt, refs, output_path):
                    Image.new("RGB", (1392, 1856), (220, 210, 200)).save(output_path, format="JPEG")
                    return ArkImageResult(output_path=output_path, request_id="req-sp-ok-1", generated_images=1)

                with patch("pet_image_tool.selling_points.generate_ark_image", side_effect=fake_ark_ok):
                    rec_ok = generate_selling_point_task(
                        output_root=state.config.output_root,
                        user=user,
                        source_image_data=src_data,
                        source_filename="coat.jpg",
                        chinese_source={"title": "连体衣", "subtitle": "保暖", "bullets": ["柔软"]},
                        translations=tr,
                        languages=["ru"],
                        aspect_ratio="3:4",
                        style_id="ozon_right_clean",
                        render_mode="ark",
                        ark_api_key="ark-test-key-123456",
                        ark_model="doubao-seedream-5-5-261028",
                        billing_log_root=state.config.log_root,
                    )

                # 2. Ark mode rejected by solid margin violation (all langs fail -> task_dir deleted), MUST still bill!
                with (
                    patch("pet_image_tool.selling_points.generate_ark_image", side_effect=fake_ark_ok),
                    patch("pet_image_tool.selling_points.detect_solid_margin_violation", return_value="检测到纯色边框"),
                ):
                    with self.assertRaises(RuntimeError):
                        generate_selling_point_task(
                            output_root=state.config.output_root,
                            user=user,
                            source_image_data=src_data,
                            source_filename="coat.jpg",
                            chinese_source={"title": "连体衣", "subtitle": "保暖", "bullets": ["柔软"]},
                            translations=tr,
                            languages=["ru"],
                            aspect_ratio="3:4",
                            style_id="ozon_right_clean",
                            render_mode="ark",
                            ark_api_key="ark-test-key-123456",
                            ark_model="doubao-seedream-5-5-261028",
                            billing_log_root=state.config.log_root,
                        )

                # 3. Ark mode uncertain error (timeout / 5xx) -> risk_images=1 (18 cents / 16 discounted)
                with patch(
                    "pet_image_tool.selling_points.generate_ark_image",
                    side_effect=ArkImageRequestError("timeout", request_id="req-sp-risk-1", status_code=504, uncertain_charge=True),
                ):
                    with self.assertRaises(RuntimeError):
                        generate_selling_point_task(
                            output_root=state.config.output_root,
                            user=user,
                            source_image_data=src_data,
                            source_filename="coat.jpg",
                            chinese_source={"title": "连体衣", "subtitle": "保暖", "bullets": ["柔软"]},
                            translations=tr,
                            languages=["ru"],
                            aspect_ratio="3:4",
                            style_id="ozon_right_clean",
                            render_mode="ark",
                            ark_api_key="ark-test-key-123456",
                            ark_model="doubao-seedream-5-5-261028",
                            billing_log_root=state.config.log_root,
                        )

                # 4. Ark mode confirmed no charge (400) -> 0 cents
                with patch(
                    "pet_image_tool.selling_points.generate_ark_image",
                    side_effect=ArkImageRequestError("bad request", request_id="req-sp-400", status_code=400, uncertain_charge=False),
                ):
                    with self.assertRaises(RuntimeError):
                        generate_selling_point_task(
                            output_root=state.config.output_root,
                            user=user,
                            source_image_data=src_data,
                            source_filename="coat.jpg",
                            chinese_source={"title": "连体衣", "subtitle": "保暖", "bullets": ["柔软"]},
                            translations=tr,
                            languages=["ru"],
                            aspect_ratio="3:4",
                            style_id="ozon_right_clean",
                            render_mode="ark",
                            ark_api_key="ark-test-key-123456",
                            ark_model="doubao-seedream-5-5-261028",
                            billing_log_root=state.config.log_root,
                        )

                # 5. Precise mode -> 0 billing events
                generate_selling_point_task(
                    output_root=state.config.output_root,
                    user=user,
                    source_image_data=src_data,
                    source_filename="coat.jpg",
                    chinese_source={"title": "连体衣", "subtitle": "保暖", "bullets": ["柔软"]},
                    translations=tr,
                    languages=["ru"],
                    aspect_ratio="3:4",
                    style_id="ozon_right_clean",
                    render_mode="precise",
                    billing_log_root=state.config.log_root,
                )

                # 6. Historical task.json without ledger entry -> counted once; rec_ok already in ledger -> NOT double-counted
                hist_dir = state.config.output_root / "selling_points" / "1" / "sp-hist-1"
                hist_dir.mkdir(parents=True, exist_ok=True)
                local_iso = datetime.now().astimezone().isoformat(timespec="seconds")
                (hist_dir / "task.json").write_text(
                    json.dumps(
                        {
                            "task_id": "sp-hist-1",
                            "created_at": local_iso,
                            "owner_user_id": 1,
                            "owner_username": "leven",
                            "style_id": "ozon_right_clean",
                            "style_name": "右侧极简圆标",
                            "aspect_ratio": "3:4",
                            "render_mode": "ark",
                            "model": "doubao-seedream-5-5-261028",
                            "outputs": [
                                {
                                    "lang": "ru",
                                    "engine": "ark",
                                    "model": "doubao-seedream-5-5-261028",
                                    "width": 1392,
                                    "height": 1856,
                                    "request_id": "req-hist-1",
                                }
                            ],
                        },
                        ensure_ascii=False,
                    ),
                    encoding="utf-8",
                )

                events = read_selling_point_billing_events(state.config.log_root)
                self.assertEqual(len(events), 4)  # ok + margin_err + risk + 400; precise excluded

                status, dash = self._http_get_json(f"{base_url}/api/consumption/cost-dashboard")
                self.assertEqual(status, 200)
                totals = dash["totals"]
                # Confirmed: rec_ok (18) + margin_err (18) + sp-hist-1 (18) = 54 cents; 9折: 16*3 = 48 cents
                self.assertEqual(totals["confirmed_images"], 3)
                self.assertEqual(totals["confirmed_cents"], 54)
                self.assertEqual(totals["discounted_confirmed_cents"], 48)
                # Risk: 1 image = 18 cents (9折 16 cents)
                self.assertEqual(totals["risk_images"], 1)
                self.assertEqual(totals["risk_cents"], 18)
                self.assertEqual(totals["discounted_risk_cents"], 16)
                # Verify rec_ok was not double counted
                sp_ok_calls = [c for c in dash["calls"] if c["task_id"] == rec_ok["task_id"]]
                self.assertEqual(len(sp_ok_calls), 1)
                self.assertIn("卖点图", sp_ok_calls[0]["product_name"])
            finally:
                server.shutdown()
                server.server_close()

    def test_store_manager_strict_isolation_in_cost_dashboard_and_summary(self) -> None:
        from datetime import datetime
        from pet_image_tool.selling_points import append_selling_point_billing_event
        from pet_image_tool.web_app import (
            _hash_password,
            _imagegen_task_dir,
            _make_handler,
            _platform_store,
        )
        SESSION_COOKIE_NAME = "pet_session"

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            state = self._build_state(root)
            store = _platform_store(state)
            store["users"] = {
                "leven": {"id": 1, "username": "leven", "password_hash": _hash_password("pass1234"), "role": "admin", "status": "active", "parent_user_id": None},
                "胡娟": {"id": 2, "username": "胡娟", "password_hash": _hash_password("pass1234"), "role": "user", "status": "active", "parent_user_id": 1},
                "小琴": {"id": 3, "username": "小琴", "password_hash": _hash_password("pass1234"), "role": "user", "status": "active", "parent_user_id": 1},
            }
            store["next_user_id"] = 4
            store["sessions"] = {
                "sess-admin": {"user_id": 1, "username": "leven"},
                "sess-hujuan": {"user_id": 2, "username": "胡娟"},
                "sess-xiaoqin": {"user_id": 3, "username": "小琴"},
            }

            local_iso = datetime.now().astimezone().isoformat(timespec="seconds")
            # Regular imagegen task for 小琴 (user 3) and unowned legacy task (no user_id)
            task_dir = _imagegen_task_dir(state.config)
            task_dir.mkdir(parents=True, exist_ok=True)
            pkg_xiaoqin = task_dir / "20261219-0001-ark.jsonl"
            pkg_xiaoqin.write_text(
                json.dumps(
                    {
                        "job_id": "j-xq-1",
                        "product_name": "小琴迷彩衣",
                        "view": "front",
                        "scene_id": "公园",
                        "provider_billing": {
                            "provider": "ark",
                            "model": "doubao-seedream-5-5-261028",
                            "input_images": 3,
                            "output_size": "2048x2048",
                            "status": "confirmed",
                            "request_id": "req-xq-reg-1",
                            "confirmed_images": 1,
                            "risk_images": 0,
                            "recorded_at": local_iso,
                        },
                    },
                    ensure_ascii=False,
                )
                + "\n",
                encoding="utf-8",
            )
            (task_dir / "20261219-0001-ark.json").write_text(
                json.dumps(
                    {
                        "task_id": "20261219-0001-ark",
                        "created_at": local_iso,
                        "user_id": 3,
                        "billing_user_id": 3,
                        "account_username": "小琴",
                        "provider": "ark",
                        "generation_model": "doubao-seedream-5-5-261028",
                        "package_path": str(pkg_xiaoqin),
                        "status": {"output_exists": 1},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            # Unowned legacy task
            (task_dir / "20261219-0002-ark.json").write_text(
                json.dumps(
                    {
                        "task_id": "20261219-0002-ark",
                        "created_at": local_iso,
                        "provider": "ark",
                        "generation_model": "doubao-seedream-5-0-260128",
                        "status": {"output_exists": 1},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )

            # Selling-point billing events for 胡娟 (user 2) and 小琴 (user 3)
            append_selling_point_billing_event(
                state.config.log_root,
                {
                    "task_id": "sp-hj-1",
                    "created_at": local_iso,
                    "recorded_at": local_iso,
                    "owner_user_id": 2,
                    "owner_username": "胡娟",
                    "provider": "ark",
                    "model": "doubao-seedream-5-5-261028",
                    "render_mode": "ark",
                    "style_id": "ozon_right_clean",
                    "style_name": "右侧极简圆标",
                    "lang": "ru",
                    "aspect_ratio": "3:4",
                    "input_images": 1,
                    "output_size": "1392x1856",
                    "output_width": 1392,
                    "output_height": 1856,
                    "request_id": "req-sp-hj-1",
                    "status": "confirmed",
                    "confirmed_images": 1,
                    "risk_images": 0,
                    "product_name": "卖点图 · 右侧极简圆标 · RU",
                },
            )
            append_selling_point_billing_event(
                state.config.log_root,
                {
                    "task_id": "sp-xq-1",
                    "created_at": local_iso,
                    "recorded_at": local_iso,
                    "owner_user_id": 3,
                    "owner_username": "小琴",
                    "provider": "ark",
                    "model": "doubao-seedream-5-5-261028",
                    "render_mode": "ark",
                    "style_id": "ozon_right_clean",
                    "style_name": "右侧极简圆标",
                    "lang": "en",
                    "aspect_ratio": "3:4",
                    "input_images": 1,
                    "output_size": "1392x1856",
                    "output_width": 1392,
                    "output_height": 1856,
                    "request_id": "req-sp-xq-1",
                    "status": "confirmed",
                    "confirmed_images": 1,
                    "risk_images": 0,
                    "product_name": "卖点图 · 右侧极简圆标 · EN",
                },
            )

            server = ThreadingHTTPServer(("127.0.0.1", 0), _make_handler(state))
            base_url = f"http://127.0.0.1:{server.server_port}"
            import threading

            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                # 1. 胡娟 sees ONLY 胡娟 (18 cents / 16 discounted), zero 小琴 or unowned records
                _, hj_dash = self._http_get_json(
                    f"{base_url}/api/consumption/cost-dashboard",
                    cookie=f"{SESSION_COOKIE_NAME}=sess-hujuan",
                )
                self.assertEqual([p["user_id"] for p in hj_dash["people"]], [2])
                self.assertEqual(hj_dash["totals"]["confirmed_cents"], 18)
                self.assertEqual(hj_dash["totals"]["discounted_confirmed_cents"], 16)
                self.assertEqual(hj_dash["totals"]["historical_cents"], 0)
                self.assertEqual([c["task_id"] for c in hj_dash["calls"]], ["sp-hj-1"])

                _, hj_daily = self._http_get_json(
                    f"{base_url}/api/consumption/operator-daily-summary",
                    cookie=f"{SESSION_COOKIE_NAME}=sess-hujuan",
                )
                self.assertEqual(len(hj_daily["rows"]), 1)
                self.assertEqual(hj_daily["rows"][0]["user_id"], 2)
                self.assertEqual(hj_daily["rows"][0]["generated_count"], 1)

                # 2. 小琴 sees ONLY 小琴 (regular 38 + selling_point 18 = 56 cents)
                _, xq_dash = self._http_get_json(
                    f"{base_url}/api/consumption/cost-dashboard",
                    cookie=f"{SESSION_COOKIE_NAME}=sess-xiaoqin",
                )
                self.assertEqual([p["user_id"] for p in xq_dash["people"]], [3])
                self.assertEqual(xq_dash["totals"]["confirmed_cents"], 56)
                self.assertEqual({c["task_id"] for c in xq_dash["calls"]}, {"20261219-0001-ark", "sp-xq-1"})

                # 3. Admin sees all managed users (胡娟 + 小琴 = 3 calls, 74 cents; unowned excluded by _visible_imagegen_tasks)
                _, adm_dash = self._http_get_json(
                    f"{base_url}/api/consumption/cost-dashboard",
                    cookie=f"{SESSION_COOKIE_NAME}=sess-admin",
                )
                self.assertEqual(len(adm_dash["calls"]), 3)
                self.assertEqual(adm_dash["totals"]["confirmed_cents"], 74)
                self.assertEqual(adm_dash["totals"]["historical_cents"], 0)
            finally:
                server.shutdown()
                server.server_close()


if __name__ == "__main__":
    unittest.main()
