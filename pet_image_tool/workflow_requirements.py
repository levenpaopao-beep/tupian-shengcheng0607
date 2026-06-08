from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from urllib import request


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

    requirements = workflow.get("production_requirements") or {}
    if not requirements.get("enabled"):
        return [
            WorkflowRequirementIssue(
                "WORKFLOW_NOT_PRODUCTION_READY",
                "当前 ComfyUI 工作流未声明产品图、模特图、场景图参考控制要求，不能用于正式批量生成。",
            )
        ]

    issues: list[WorkflowRequirementIssue] = []
    issues.extend(_missing_local_file_issues(workflow_template_path, requirements))
    issues.extend(_missing_node_issues(workflow, requirements, object_info))
    return issues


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


def _missing_node_issues(workflow: dict, requirements: dict, object_info: dict | None) -> list[WorkflowRequirementIssue]:
    required_nodes = [str(node) for node in requirements.get("required_comfyui_nodes", [])]
    if not required_nodes:
        return []
    if object_info is None:
        endpoint = str(workflow.get("endpoint", "http://127.0.0.1:8188/prompt"))
        base_url = endpoint.rsplit("/", 1)[0]
        try:
            object_info = fetch_comfyui_object_info(base_url)
        except Exception as exc:  # noqa: BLE001
            return [WorkflowRequirementIssue("COMFYUI_NODE_CHECK_FAILED", f"无法读取 ComfyUI 节点列表: {exc}")]

    available = set(object_info)
    return [
        WorkflowRequirementIssue("REQUIRED_COMFYUI_NODE_MISSING", f"缺少 ComfyUI 节点: {node}")
        for node in required_nodes
        if node not in available
    ]


def fetch_comfyui_object_info(base_url: str) -> dict:
    normalized = base_url.rstrip("/")
    req = request.Request(f"{normalized}/object_info", method="GET")
    with request.urlopen(req, timeout=5) as response:
        return json.loads(response.read().decode("utf-8"))


def _resolve_requirement_path(project_root: Path, path_text: str) -> Path:
    path = Path(path_text).expanduser()
    if path.is_absolute():
        return path
    return project_root / path
