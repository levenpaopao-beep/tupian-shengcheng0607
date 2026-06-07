from __future__ import annotations

import argparse
from pathlib import Path

from .batch import discover_product_inputs
from .comfyui import check_comfyui_endpoint, list_comfyui_checkpoints, switch_workflow_template
from .config import load_config
from .service import PipelineService
from .ui import launch_app


def main() -> None:
    parser = argparse.ArgumentParser(description="Pet apparel image pipeline")
    parser.add_argument("--config", default="config/app.yaml")
    parser.add_argument("--ui", action="store_true", help="Launch desktop UI")
    parser.add_argument("--product", help="Run a single product by id or name")
    parser.add_argument("--input-root", help="Folder containing the 6 required input images")
    parser.add_argument("--batch-root", help="Root folder containing per-product input folders")
    parser.add_argument("--prepare-raw", help="Raw product folder containing 6 original images")
    parser.add_argument("--prepared-root", help="Output root for standardized input bundles")
    parser.add_argument("--init-workspace", action="store_true", help="Create missing operational folders and defaults")
    parser.add_argument("--check-comfyui", help="Check a ComfyUI base URL such as http://127.0.0.1:8188")
    parser.add_argument("--list-comfyui-models", help="List ComfyUI checkpoints from a base URL such as http://127.0.0.1:8188")
    parser.add_argument("--use-starter-workflow", action="store_true", help="Switch config to the starter ComfyUI workflow template")
    args = parser.parse_args()

    config_path = Path(args.config)
    if args.ui or (
        not args.product
        and not args.batch_root
        and not args.prepare_raw
        and not args.prepared_root
        and not args.init_workspace
        and not args.check_comfyui
        and not args.list_comfyui_models
        and not args.use_starter_workflow
    ):
        launch_app(config_path)
        return

    config = load_config(config_path)
    service = PipelineService()
    if args.init_workspace:
        result = service.bootstrap_workspace(Path.cwd(), config_path)
        print(f"initialized {len(result.created_paths)} paths")
        for path in result.created_paths:
            print(path)
        return

    if args.check_comfyui:
        result = check_comfyui_endpoint(args.check_comfyui)
        print(f"ok={result.ok} endpoint={result.endpoint} message={result.message}")
        return

    if args.list_comfyui_models:
        result = list_comfyui_checkpoints(args.list_comfyui_models)
        print(f"ok={result.ok} endpoint={result.endpoint} message={result.message}")
        for checkpoint in result.checkpoints:
            print(checkpoint)
        return

    if args.use_starter_workflow:
        starter_path = Path.cwd() / "workflows" / "comfyui_starter_pet_scene.json"
        switch_workflow_template(config_path, starter_path)
        print(f"switched workflow_template_path -> {starter_path}")
        return

    if args.product and args.input_root:
        summary = service.run(config, Path(args.input_root), args.product)
        print(f"single-run total={summary.total} succeeded={summary.succeeded} failed={summary.failed}")
        return

    if args.prepare_raw and args.prepared_root:
        bundle = service.prepare_inputs(Path(args.prepare_raw), Path(args.prepared_root))
        print(f"prepared {bundle.product_name} -> {bundle.input_root}")
        return

    if args.batch_root:
        summary = service.run_batch(config, Path(args.batch_root))
        print(service.format_batch_summary(summary))
        return

    parser.error("Use --ui, --init-workspace, --check-comfyui, --use-starter-workflow, or provide --product with --input-root, or provide --batch-root, or provide --prepare-raw with --prepared-root")


if __name__ == "__main__":
    main()
