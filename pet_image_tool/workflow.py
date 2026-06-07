from __future__ import annotations

import json
import mimetypes
from pathlib import Path
import time
from urllib import parse
from urllib import request

from PIL import Image, ImageDraw

from .models import RenderJob, RenderResult


class WorkflowAdapter:
    def __init__(self, fail_once: bool = False) -> None:
        self.fail_once = fail_once
        self.attempts_by_job: dict[str, int] = {}

    def run(self, job: RenderJob, workflow_template_path: Path) -> RenderResult:
        workflow = json.loads(workflow_template_path.read_text(encoding="utf-8"))
        self.attempts_by_job[job.job_id] = self.attempts_by_job.get(job.job_id, 0) + 1
        if self.fail_once and self.attempts_by_job[job.job_id] == 1:
            return RenderResult(status="failed", output_files=[], error_code="engine_once", error_message="Simulated first failure")

        if workflow.get("engine_mode") == "comfyui_http":
            return self._submit_comfyui_job(job, workflow_template_path, workflow)

        output_file = job.output_path
        output_file.parent.mkdir(parents=True, exist_ok=True)
        source = Image.open(job.input_images["model_front"]).convert("RGB")
        background = Image.open(job.input_images["product_front"]).convert("RGB").resize(source.size)
        blended = Image.blend(background, source, alpha=0.5)
        draw = ImageDraw.Draw(blended)
        label = f"{workflow['workflow_id']} | {job.product_name} | {job.scene_id} | {job.model_breed}"
        draw.rectangle((0, 0, blended.size[0], 18), fill=(0, 0, 0))
        draw.text((4, 4), label, fill=(255, 255, 255))
        blended.save(output_file)
        return RenderResult(status="success", output_files=[output_file])

    def build_comfyui_payload(self, job: RenderJob, workflow_template_path: Path) -> dict:
        workflow = json.loads(workflow_template_path.read_text(encoding="utf-8"))
        prompt = json.loads(json.dumps(workflow["prompt_template"], ensure_ascii=False))
        replacements = {
            "{{input.product_front}}": str(job.input_images["product_front"]),
            "{{input.product_back}}": str(job.input_images["product_back"]),
            "{{input.product_side}}": str(job.input_images["product_side"]),
            "{{input.model_front}}": str(job.input_images["model_front"]),
            "{{input.model_back}}": str(job.input_images["model_back"]),
            "{{input.model_side}}": str(job.input_images["model_side"]),
            "{{job.scene_id}}": job.scene_id,
            "{{job.product_name}}": job.product_name,
            "{{job.product_id}}": job.product_id,
            "{{job.category}}": job.category,
            "{{job.subcategory}}": job.subcategory,
            "{{job.model_breed}}": job.model_breed,
            "{{job.model_species}}": job.model_species,
            "{{rule.scene}}": str(job.locked_params.get("rule_scene", job.scene_id)),
            "{{rule.light}}": str(job.locked_params.get("rule_light", "")),
            "{{rule.elements}}": str(job.locked_params.get("rule_elements", "")),
            "{{rule.style}}": str(job.locked_params.get("rule_visual_style", job.locked_params.get("style", ""))),
            "{{rule.focus}}": str(job.locked_params.get("rule_focus", "")),
            "{{rule.constraints}}": str(job.locked_params.get("rule_constraints", "")),
            "{{model.reference}}": str(job.locked_params.get("model_reference", "")),
            "{{scene.background}}": str(job.locked_params.get("scene_background", "")),
        }
        prompt = self._replace_tokens(prompt, replacements)
        return {"client_id": job.job_id, "prompt": prompt}

    def _submit_comfyui_job(self, job: RenderJob, workflow_template_path: Path, workflow: dict) -> RenderResult:
        endpoint = workflow["endpoint"]
        base_url = endpoint.rsplit("/", 1)[0]
        if workflow.get("upload_inputs", False):
            payload = self._build_uploaded_comfyui_payload(job, workflow_template_path, base_url)
        else:
            payload = self.build_comfyui_payload(job, workflow_template_path)
        if isinstance(payload, RenderResult):
            return payload
        req = request.Request(
            endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with request.urlopen(req, timeout=15) as response:
                submit_payload = json.loads(response.read().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            return RenderResult(status="failed", output_files=[], error_code="comfyui_http", error_message=str(exc))

        prompt_id = submit_payload.get("prompt_id")
        if not prompt_id:
            return RenderResult(status="failed", output_files=[], error_code="comfyui_prompt", error_message="ComfyUI response missing prompt_id")

        history = self._wait_for_comfyui_history(
            base_url=base_url,
            prompt_id=str(prompt_id),
            timeout_seconds=float(workflow.get("history_timeout_seconds", 300)),
            poll_interval_seconds=float(workflow.get("history_poll_interval_seconds", 2)),
        )
        if history is None:
            return RenderResult(status="failed", output_files=[], error_code="comfyui_timeout", error_message=f"Timed out waiting for prompt {prompt_id}")

        image_ref = self._first_history_image(history, str(prompt_id))
        if image_ref is None:
            return RenderResult(status="failed", output_files=[], error_code="comfyui_output", error_message=f"No image output found for prompt {prompt_id}")

        output_file = job.output_path
        output_file.parent.mkdir(parents=True, exist_ok=True)
        view_url = self._build_view_url(base_url, image_ref)
        try:
            with request.urlopen(view_url, timeout=60) as response:
                output_file.write_bytes(response.read())
        except Exception as exc:  # noqa: BLE001
            return RenderResult(status="failed", output_files=[], error_code="comfyui_download", error_message=str(exc))
        return RenderResult(status="success", output_files=[output_file])

    def _build_uploaded_comfyui_payload(self, job: RenderJob, workflow_template_path: Path, base_url: str) -> dict | RenderResult:
        upload_paths = {
            "{{input.product_front}}": job.input_images["product_front"],
            "{{input.product_back}}": job.input_images["product_back"],
            "{{input.product_side}}": job.input_images["product_side"],
            "{{input.model_front}}": job.input_images["model_front"],
            "{{input.model_back}}": job.input_images["model_back"],
            "{{input.model_side}}": job.input_images["model_side"],
            "{{model.reference}}": Path(job.locked_params.get("model_reference", "")),
            "{{scene.background}}": Path(job.locked_params.get("scene_background", "")),
        }
        uploaded: dict[str, str] = {}
        for token, path in upload_paths.items():
            if not path.exists():
                continue
            try:
                uploaded[token] = self._upload_comfyui_image(base_url, path)
            except Exception as exc:  # noqa: BLE001
                return RenderResult(status="failed", output_files=[], error_code="comfyui_upload", error_message=str(exc))

        workflow = json.loads(workflow_template_path.read_text(encoding="utf-8"))
        prompt = json.loads(json.dumps(workflow["prompt_template"], ensure_ascii=False))
        replacements = {
            "{{job.scene_id}}": job.scene_id,
            "{{job.product_name}}": job.product_name,
            "{{job.product_id}}": job.product_id,
            "{{job.category}}": job.category,
            "{{job.subcategory}}": job.subcategory,
            "{{job.model_breed}}": job.model_breed,
            "{{job.model_species}}": job.model_species,
            "{{rule.scene}}": str(job.locked_params.get("rule_scene", job.scene_id)),
            "{{rule.light}}": str(job.locked_params.get("rule_light", "")),
            "{{rule.elements}}": str(job.locked_params.get("rule_elements", "")),
            "{{rule.style}}": str(job.locked_params.get("rule_visual_style", job.locked_params.get("style", ""))),
            "{{rule.focus}}": str(job.locked_params.get("rule_focus", "")),
            "{{rule.constraints}}": str(job.locked_params.get("rule_constraints", "")),
            **uploaded,
        }
        prompt = self._replace_tokens(prompt, replacements)
        return {"client_id": job.job_id, "prompt": prompt}

    def _upload_comfyui_image(self, base_url: str, image_path: Path) -> str:
        boundary = f"----pet-image-tool-{int(time.time() * 1000000)}"
        content_type = mimetypes.guess_type(image_path.name)[0] or "application/octet-stream"
        body = b"".join(
            [
                f"--{boundary}\r\n".encode("utf-8"),
                f'Content-Disposition: form-data; name="image"; filename="{image_path.name}"\r\n'.encode("utf-8"),
                f"Content-Type: {content_type}\r\n\r\n".encode("utf-8"),
                image_path.read_bytes(),
                b"\r\n",
                f"--{boundary}\r\n".encode("utf-8"),
                b'Content-Disposition: form-data; name="type"\r\n\r\n',
                b"input\r\n",
                f"--{boundary}\r\n".encode("utf-8"),
                b'Content-Disposition: form-data; name="overwrite"\r\n\r\n',
                b"true\r\n",
                f"--{boundary}--\r\n".encode("utf-8"),
            ]
        )
        req = request.Request(
            f"{base_url}/upload/image",
            data=body,
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
            method="POST",
        )
        with request.urlopen(req, timeout=60) as response:
            payload = json.loads(response.read().decode("utf-8"))
        return str(payload.get("name") or image_path.name)

    def _wait_for_comfyui_history(
        self,
        base_url: str,
        prompt_id: str,
        timeout_seconds: float,
        poll_interval_seconds: float,
    ) -> dict | None:
        deadline = time.monotonic() + timeout_seconds
        history_url = f"{base_url}/history/{parse.quote(prompt_id)}"
        while time.monotonic() <= deadline:
            try:
                with request.urlopen(history_url, timeout=15) as response:
                    payload = json.loads(response.read().decode("utf-8"))
            except Exception:  # noqa: BLE001
                payload = {}
            if payload.get(prompt_id):
                return payload
            time.sleep(poll_interval_seconds)
        return None

    def _first_history_image(self, history: dict, prompt_id: str) -> dict | None:
        prompt_history = history.get(prompt_id, {})
        outputs = prompt_history.get("outputs", {})
        for node_output in outputs.values():
            images = node_output.get("images", [])
            if images:
                return images[0]
        return None

    def _build_view_url(self, base_url: str, image_ref: dict) -> str:
        query = {
            "filename": image_ref.get("filename", ""),
            "type": image_ref.get("type", "output"),
            "subfolder": image_ref.get("subfolder", ""),
        }
        return f"{base_url}/view?{parse.urlencode(query)}"

    @classmethod
    def _replace_tokens(cls, value, replacements: dict[str, str]):
        if isinstance(value, dict):
            return {key: cls._replace_tokens(item, replacements) for key, item in value.items()}
        if isinstance(value, list):
            return [cls._replace_tokens(item, replacements) for item in value]
        if isinstance(value, str):
            updated = value
            for token, replacement in replacements.items():
                updated = updated.replace(token, replacement)
            return updated
        return value
