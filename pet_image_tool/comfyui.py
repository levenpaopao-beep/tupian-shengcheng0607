from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path


@dataclass(slots=True)
class ComfyUIHealth:
    ok: bool
    endpoint: str
    message: str


@dataclass(slots=True)
class ComfyUICheckpoints:
    ok: bool
    endpoint: str
    checkpoints: list[str]
    message: str


def check_comfyui_endpoint(base_url: str) -> ComfyUIHealth:
    normalized = base_url.rstrip("/")
    return ComfyUIHealth(ok=False, endpoint=normalized, message="当前版本已移除 ComfyUI 出图逻辑，请使用 AI 生图。")


def list_comfyui_checkpoints(base_url: str) -> ComfyUICheckpoints:
    normalized = base_url.rstrip("/")
    return ComfyUICheckpoints(
        ok=False,
        endpoint=normalized,
        checkpoints=[],
        message="当前版本已移除 ComfyUI 出图逻辑，请使用 AI 生图。",
    )


def switch_workflow_template(config_path: Path, workflow_template_path: Path) -> None:
    payload = json.loads(config_path.read_text(encoding="utf-8"))
    payload["workflow_template_path"] = str(workflow_template_path)
    config_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
