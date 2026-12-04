from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import shutil

from .config import load_config


@dataclass(slots=True)
class WorkspaceBootstrapResult:
    created_paths: list[Path]


def bootstrap_workspace(project_root: Path, config_path: Path) -> WorkspaceBootstrapResult:
    created_paths: list[Path] = []
    for folder_name in [
        "prepared_inputs",
        "batch_inputs_raw",
        "batch_inputs_ready",
    ]:
        path = project_root / folder_name
        if not path.exists():
            path.mkdir(parents=True, exist_ok=True)
            created_paths.append(path)

    config = load_config(config_path)
    for path in [config.output_root, config.log_root, config.workflow_template_path.parent]:
        if not path.exists():
            path.mkdir(parents=True, exist_ok=True)
            created_paths.append(path)

    workflow_path = config.workflow_template_path
    if not workflow_path.exists():
        source = project_root / "workflows" / "spring_summer_top.json"
        if source.exists() and source != workflow_path:
            shutil.copy2(source, workflow_path)
        else:
            workflow_path.write_text(
                """{
  "workflow_id": "spring-summer-top",
  "engine_mode": "doubao-primary",
  "supported_subcategories": ["春夏T恤", "马甲"],
  "required_inputs": ["model_front", "model_back", "model_side"],
  "view_map": {"front": "model_front", "back": "model_back"},
  "prompt_template": {
    "10": {"inputs": {"product_image": "{{input.model_view}}", "scene_image": "{{scene.background}}"}},
    "11": {"inputs": {"model_image": "{{model.reference}}", "scene_name": "{{job.scene_id}}", "product_name": "{{job.product_name}}"}}
  }
}""",
                encoding="utf-8",
            )
        created_paths.append(workflow_path)

    return WorkspaceBootstrapResult(created_paths=created_paths)
