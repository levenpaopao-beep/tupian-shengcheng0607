from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


@dataclass(slots=True)
class WorkflowRequirementIssue:
    code: str
    message: str


def production_requirement_issues(workflow_template_path: Path, object_info: dict | None = None) -> list[WorkflowRequirementIssue]:
    if not workflow_template_path.exists():
        return [WorkflowRequirementIssue("WORKFLOW_MISSING", f"工作流模板不存在: {workflow_template_path}")]
    try:
        workflow = json.loads(workflow_template_path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        return [WorkflowRequirementIssue("WORKFLOW_INVALID", str(exc))]

    if workflow.get("starter_only"):
        return [
            WorkflowRequirementIssue(
                "STARTER_WORKFLOW_BLOCKED",
                "当前仍是 starter 工作流，产品图和场景图没有接入生成链路，不能用于正式生成。",
            )
        ]

    if workflow.get("engine_mode") != "comfyui_http":
        return []

    return [
        WorkflowRequirementIssue(
            "COMFYUI_REMOVED",
            "当前版本已移除 ComfyUI 出图入口，请使用 AI 生图。",
        )
    ]


def _missing_local_file_issues(workflow_template_path: Path, requirements: dict) -> list[WorkflowRequirementIssue]:
    project_root = workflow_template_path.parent.parent
    issues: list[WorkflowRequirementIssue] = []
    for item in requirements.get("required_local_files", []):
        label = str(item.get("label") or "本地模型文件")
        paths = item.get("paths") or []
        resolved = [_resolve_requirement_path(project_root, str(path)) for path in paths]
        if not resolved or not any(path.exists() for path in resolved):
            expected = " 或 ".join(str(path) for path in resolved) if resolved else label
            issues.append(WorkflowRequirementIssue("REQUIRED_MODEL_FILE_MISSING", f"缺少 {label}: {expected}"))
    return issues


def _resolve_requirement_path(project_root: Path, path_text: str) -> Path:
    path = Path(path_text).expanduser()
    if path.is_absolute():
        return path
    return project_root / path
