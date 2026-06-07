from __future__ import annotations

import json
from pathlib import Path

from .models import AppConfig


def load_config(path: Path) -> AppConfig:
    payload = json.loads(path.read_text(encoding="utf-8"))
    return AppConfig(
        general_rules_path=Path(payload["general_rules_path"]),
        pipeline_rules_path=Path(payload["pipeline_rules_path"]),
        product_data_path=Path(payload["product_data_path"]),
        model_library_path=Path(payload["model_library_path"]),
        scene_library_path=Path(payload["scene_library_path"]),
        output_root=Path(payload["output_root"]),
        log_root=Path(payload["log_root"]),
        workflow_template_path=Path(payload["workflow_template_path"]),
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
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
