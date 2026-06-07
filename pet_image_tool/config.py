from __future__ import annotations

import json
from pathlib import Path

from .models import AppConfig


def load_config(path: Path) -> AppConfig:
    payload = json.loads(path.read_text(encoding="utf-8"))
    project_root = path.parent.parent
    return AppConfig(
        general_rules_path=_resolve_existing_or_copy(Path(payload["general_rules_path"])),
        pipeline_rules_path=_resolve_existing_or_copy(Path(payload["pipeline_rules_path"])),
        product_data_path=Path(payload["product_data_path"]),
        model_library_path=Path(payload["model_library_path"]),
        scene_library_path=Path(payload["scene_library_path"]),
        output_root=Path(payload["output_root"]),
        log_root=Path(payload["log_root"]),
        workflow_template_path=Path(payload["workflow_template_path"]),
        prompt_template_path=_resolve_existing_or_copy(Path(payload.get("prompt_template_path", project_root / "全局Prompt模板.md"))),
        anchor_rules_path=_resolve_existing_or_copy(Path(payload.get("anchor_rules_path", project_root / "正反面锚定标准.md"))),
    )


def save_config(path: Path, config: AppConfig) -> None:
    payload = {
        "general_rules_path": str(config.general_rules_path),
        "pipeline_rules_path": str(config.pipeline_rules_path),
        "product_data_path": str(config.product_data_path),
        "model_library_path": str(config.model_library_path),
        "scene_library_path": str(config.scene_library_path),
        "output_root": str(config.output_root),
        "log_root": str(config.log_root),
        "workflow_template_path": str(config.workflow_template_path),
    }
    if config.prompt_template_path is not None:
        payload["prompt_template_path"] = str(config.prompt_template_path)
    if config.anchor_rules_path is not None:
        payload["anchor_rules_path"] = str(config.anchor_rules_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _resolve_existing_or_copy(path: Path) -> Path:
    if path.exists():
        return path
    copy_path = path.with_name(f"{path.stem}_副本{path.suffix}")
    if copy_path.exists():
        return copy_path
    return path
