from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from urllib import request


@dataclass(slots=True)
class ComfyUIHealth:
    ok: bool
    endpoint: str
    message: str


def check_comfyui_endpoint(base_url: str) -> ComfyUIHealth:
    normalized = base_url.rstrip("/")
    candidates = [f"{normalized}/system_stats", f"{normalized}/object_info"]
    last_error = ""
    for url in candidates:
        req = request.Request(url, method="GET")
        try:
            with request.urlopen(req, timeout=5) as response:
                response.read()
            return ComfyUIHealth(ok=True, endpoint=normalized, message=f"ComfyUI reachable via {url}")
        except Exception as exc:  # noqa: BLE001
            last_error = str(exc)
    return ComfyUIHealth(ok=False, endpoint=normalized, message=last_error or "Unable to reach ComfyUI")


def switch_workflow_template(config_path: Path, workflow_template_path: Path) -> None:
    payload = json.loads(config_path.read_text(encoding="utf-8"))
    payload["workflow_template_path"] = str(workflow_template_path)
    config_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
