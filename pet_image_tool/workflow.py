from __future__ import annotations

import json
from pathlib import Path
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
            "{{model.reference}}": str(job.locked_params.get("model_reference", "")),
            "{{scene.background}}": str(job.locked_params.get("scene_background", "")),
        }
        prompt = self._replace_tokens(prompt, replacements)
        return {"client_id": job.job_id, "prompt": prompt}

    def _submit_comfyui_job(self, job: RenderJob, workflow_template_path: Path, workflow: dict) -> RenderResult:
        payload = self.build_comfyui_payload(job, workflow_template_path)
        endpoint = workflow["endpoint"]
        req = request.Request(
            endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with request.urlopen(req, timeout=15) as response:
                body = response.read().decode("utf-8")
        except Exception as exc:  # noqa: BLE001
            return RenderResult(status="failed", output_files=[], error_code="comfyui_http", error_message=str(exc))

        output_file = job.output_path
        output_file.parent.mkdir(parents=True, exist_ok=True)
        output_file.write_text(body, encoding="utf-8")
        return RenderResult(status="success", output_files=[output_file])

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
