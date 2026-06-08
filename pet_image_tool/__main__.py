from __future__ import annotations

import argparse
from pathlib import Path

from .batch import discover_product_inputs
from .comfyui import check_comfyui_endpoint, list_comfyui_checkpoints, switch_workflow_template
from .config import load_config
from .models import RenderSelection
from .service import PipelineService
from .ui import launch_app
from .web_app import launch_web_app


def build_cli_selection(model_breed: str | None, scenes: list[str] | None) -> RenderSelection | None:
    breed = (model_breed or "").strip()
    scene_names = [scene.strip() for scene in scenes or [] if scene.strip()]
    if not breed and not scene_names:
        return None
    return RenderSelection(model_breed=breed, scene_names=scene_names)


def main() -> None:
    parser = argparse.ArgumentParser(description="Pet apparel image pipeline")
    parser.add_argument("--config", default="config/app.yaml")
    parser.add_argument("--ui", action="store_true", help="Launch desktop UI")
    parser.add_argument("--web", action="store_true", help="Launch local web UI")
    parser.add_argument("--web-host", default="127.0.0.1", help="Host for local web UI")
    parser.add_argument("--web-port", type=int, default=8765, help="Port for local web UI")
    parser.add_argument("--product", help="Run a single product by id or name")
    parser.add_argument("--input-root", help="Folder containing the 6 required input images")
    parser.add_argument("--max-jobs", type=int, help="Limit single-product planning/run to the first N jobs for smoke testing")
    parser.add_argument("--batch-root", help="Root folder containing per-product input folders")
    parser.add_argument("--prepare-raw", help="Raw product folder containing 6 original images")
    parser.add_argument("--prepared-root", help="Output root for standardized input bundles")
    parser.add_argument("--preflight", action="store_true", help="Preview jobs and environment checks without rendering")
    parser.add_argument("--readiness-check", action="store_true", help="Run a production readiness check for a single product")
    parser.add_argument("--audit-outputs", action="store_true", help="Audit generated outputs and write a review manifest")
    parser.add_argument(
        "--export-review-csv",
        nargs="?",
        const="",
        help="Export review_manifest.json to CSV. Optionally provide an output path.",
    )
    parser.add_argument(
        "--export-imagegen-jobs",
        nargs="?",
        const="",
        help="Export planned $imagegen jobs to JSONL. Optionally provide an output path.",
    )
    parser.add_argument("--imagegen-output-root", help="Override output root written into exported $imagegen job package")
    parser.add_argument("--export-delivery-package", help="Export pending $imagegen review items for a product/model to a delivery folder")
    parser.add_argument("--validate-delivery-package", help="Validate a delivery package folder after export")
    parser.add_argument("--min-output-width", type=int, default=512, help="Minimum generated image width for output audit")
    parser.add_argument("--min-output-height", type=int, default=512, help="Minimum generated image height for output audit")
    parser.add_argument("--min-product-similarity", type=float, default=0.0, help="Minimum local product-reference similarity score for output audit")
    parser.add_argument("--audit-view-anchors", action="store_true", help="Use local visual classification to verify generated front/back/side anchors")
    parser.add_argument("--preview-review-regeneration", action="store_true", help="Preview review items that would be regenerated without rendering")
    parser.add_argument("--regenerate-review-items", action="store_true", help="Rerun items marked regenerate in the review manifest")
    parser.add_argument("--max-review-regeneration-items", type=int, help="Limit review regeneration preview/run to the first N selected items")
    parser.add_argument(
        "--include-auto-failed-review-items",
        action="store_true",
        help="When regenerating review items, include automatically failed audit items, not only manually marked regenerate items",
    )
    parser.add_argument("--import-imagegen-output", help="Import a $imagegen output file into review_manifest.json")
    parser.add_argument("--imagegen-prompt-summary", default="", help="Prompt summary for --import-imagegen-output traceability")
    parser.add_argument("--imagegen-reference-image", action="append", help="Reference image used by --import-imagegen-output. Can be repeated.")
    parser.add_argument("--scene-id", help="Scene id/name for --import-imagegen-output")
    parser.add_argument("--view", choices=["front", "back", "side"], help="View for --import-imagegen-output")
    parser.add_argument("--build-asset-libraries", action="store_true", help="Create or supplement local model/scene prompt JSON libraries")
    parser.add_argument("--import-scene-presets", help="Import and rename recommended scene images into the configured scene library")
    parser.add_argument("--add-scene", help="Create a scene preset with this name")
    parser.add_argument("--scene-image", action="append", help="Reference image for --add-scene. Can be repeated.")
    parser.add_argument("--scene-category", default="", help="Category for --add-scene")
    parser.add_argument("--scene-note", default="", help="Scene note used to generate prompt")
    parser.add_argument("--scene-default-model", default="", help="Default model breed for --add-scene")
    parser.add_argument("--delete-scene", help="Delete a scene preset by name")
    parser.add_argument("--add-model", help="Create a model preset with this name")
    parser.add_argument("--model-image", help="Reference image for --add-model")
    parser.add_argument("--model-species", default="dog", help="dog or cat for --add-model")
    parser.add_argument("--model-note", default="", help="Model note used to generate prompt")
    parser.add_argument("--delete-model", help="Delete a model preset by name")
    parser.add_argument("--model-breed", help="Manual model breed override")
    parser.add_argument("--scene", action="append", help="Manual scene override. Repeat for multiple scenes.")
    parser.add_argument("--init-workspace", action="store_true", help="Create missing operational folders and defaults")
    parser.add_argument("--check-comfyui", help="Check a ComfyUI base URL such as http://127.0.0.1:8188")
    parser.add_argument("--list-comfyui-models", help="List ComfyUI checkpoints from a base URL such as http://127.0.0.1:8188")
    parser.add_argument("--use-starter-workflow", action="store_true", help="Switch config to the starter ComfyUI workflow template")
    parser.add_argument("--use-openai-image-workflow", action="store_true", help="Switch config to the OpenAI Image API edit workflow template")
    args = parser.parse_args()

    config_path = Path(args.config)
    if args.web:
        launch_web_app(config_path, host=args.web_host, port=args.web_port)
        return

    if args.ui or (
        not args.product
        and not args.batch_root
        and not args.preflight
        and not args.readiness_check
        and not args.audit_outputs
        and args.export_review_csv is None
        and args.export_imagegen_jobs is None
        and not args.export_delivery_package
        and not args.validate_delivery_package
        and not args.preview_review_regeneration
        and not args.regenerate_review_items
        and not args.import_imagegen_output
        and not args.build_asset_libraries
        and not args.import_scene_presets
        and not args.add_scene
        and not args.delete_scene
        and not args.add_model
        and not args.delete_model
        and not args.prepare_raw
        and not args.prepared_root
        and not args.init_workspace
        and not args.check_comfyui
        and not args.list_comfyui_models
        and not args.use_starter_workflow
        and not args.use_openai_image_workflow
        and not args.web
    ):
        launch_app(config_path)
        return

    if args.use_starter_workflow:
        starter_path = Path.cwd() / "workflows" / "comfyui_starter_pet_scene.json"
        switch_workflow_template(config_path, starter_path)
        print(f"switched workflow_template_path -> {starter_path}")
        return

    if args.use_openai_image_workflow:
        starter_path = Path.cwd() / "workflows" / "openai_image_edit_pet_scene.json"
        switch_workflow_template(config_path, starter_path)
        print(f"switched workflow_template_path -> {starter_path}")
        return

    config = load_config(config_path)
    service = PipelineService()
    selection = build_cli_selection(args.model_breed, args.scene)
    if args.init_workspace:
        result = service.bootstrap_workspace(Path.cwd(), config_path)
        print(f"initialized {len(result.created_paths)} paths")
        for path in result.created_paths:
            print(path)
        return

    if args.audit_outputs:
        view_classifier = None
        if args.audit_view_anchors:
            from .view_classifier import CLIPViewClassifier

            view_classifier = CLIPViewClassifier()
        report = service.audit_outputs(
            config,
            min_width=args.min_output_width,
            min_height=args.min_output_height,
            min_product_similarity=args.min_product_similarity,
            view_classifier=view_classifier,
        )
        service.write_review_manifest(config, report)
        print(service.format_output_audit_report(report))
        return

    if args.export_review_csv is not None:
        output_path = Path(args.export_review_csv) if args.export_review_csv else None
        csv_path = service.export_review_manifest_csv(config, output_path)
        print(f"review-csv: {csv_path}")
        return

    if args.export_imagegen_jobs is not None:
        output_path = Path(args.export_imagegen_jobs) if args.export_imagegen_jobs else None
        if args.batch_root:
            package_path = service.export_imagegen_batch_job_package(
                config,
                batch_root=Path(args.batch_root),
                output_path=output_path,
                selection=selection,
                max_jobs=args.max_jobs,
                output_root=Path(args.imagegen_output_root).expanduser() if args.imagegen_output_root else None,
            )
        else:
            if not args.product or not args.input_root:
                parser.error("--export-imagegen-jobs requires --product and --input-root, or --batch-root")
            package_path = service.export_imagegen_job_package(
                config,
                input_root=Path(args.input_root),
                product_ref=args.product,
                output_path=output_path,
                selection=selection,
                max_jobs=args.max_jobs,
                output_root=Path(args.imagegen_output_root).expanduser() if args.imagegen_output_root else None,
            )
        print(f"imagegen-jobs: {package_path}")
        return

    if args.export_delivery_package:
        if not args.product or not args.model_breed:
            parser.error("--export-delivery-package requires --product and --model-breed")
        package_root = service.export_delivery_package(
            config,
            product_name=args.product,
            model_breed=args.model_breed,
            output_root=Path(args.export_delivery_package),
        )
        print(f"delivery-package: {package_root}")
        return

    if args.validate_delivery_package:
        report = service.validate_delivery_package(Path(args.validate_delivery_package))
        print(service.format_delivery_validation_report(report))
        return

    if args.preview_review_regeneration:
        plan = service.preview_review_regeneration_plan(
            config,
            include_auto_failed=args.include_auto_failed_review_items,
            max_items=args.max_review_regeneration_items,
        )
        print(service.format_review_regeneration_plan(plan))
        return

    if args.regenerate_review_items:
        view_classifier = None
        if args.audit_view_anchors:
            from .view_classifier import CLIPViewClassifier

            view_classifier = CLIPViewClassifier()
        summary = service.regenerate_review_items(
            config,
            min_width=args.min_output_width,
            min_height=args.min_output_height,
            min_product_similarity=args.min_product_similarity,
            include_auto_failed=args.include_auto_failed_review_items,
            max_items=args.max_review_regeneration_items,
            view_classifier=view_classifier,
        )
        print(f"review-regenerate total={summary.total} succeeded={summary.succeeded} failed={summary.failed}")
        return

    if args.import_imagegen_output:
        if not args.product or not args.model_breed or not args.scene_id or not args.view or not args.input_root:
            parser.error("--import-imagegen-output requires --product, --model-breed, --scene-id, --view, and --input-root")
        manifest_path = service.import_imagegen_output_to_review(
            config,
            product_name=args.product,
            model_breed=args.model_breed,
            scene_id=args.scene_id,
            view=args.view,
            output_path=Path(args.import_imagegen_output),
            input_root=Path(args.input_root),
            prompt_summary=args.imagegen_prompt_summary,
            reference_images=[Path(path) for path in args.imagegen_reference_image or []],
        )
        print(f"imagegen-review-import: {manifest_path}")
        return

    if args.build_asset_libraries:
        result = service.build_asset_prompt_libraries(config)
        print(
            "asset libraries updated "
            f"models_added={result.models_added}/{result.models_total} "
            f"scenes_added={result.scenes_added}/{result.scenes_total}"
        )
        print(result.model_library_path)
        print(result.scene_library_path)
        return

    if args.import_scene_presets:
        imported = service.import_scene_presets(config, Path(args.import_scene_presets))
        print(f"imported {len(imported)} scene presets")
        for preset in imported:
            print(f"{preset.scene_id}\t{preset.category}\t{preset.default_model_breed}\t{len(preset.variants)}")
        return

    if args.add_scene:
        if not args.scene_image:
            parser.error("--add-scene requires --scene-image")
        preset = service.create_scene_preset(
            config,
            scene_name=args.add_scene,
            category=args.scene_category,
            note=args.scene_note,
            image_paths=[Path(path) for path in args.scene_image],
            default_model_breed=args.scene_default_model,
        )
        print(f"created scene preset {preset.scene_id}")
        print(preset.positive_prompt)
        return

    if args.delete_scene:
        print(f"deleted={service.delete_scene_preset(config, args.delete_scene)} scene={args.delete_scene}")
        return

    if args.add_model:
        if not args.model_image:
            parser.error("--add-model requires --model-image")
        preset = service.create_model_preset(
            config,
            model_name=args.add_model,
            species=args.model_species,
            breed=args.model_breed or "",
            note=args.model_note,
            reference_image=Path(args.model_image),
        )
        print(f"created model preset {preset.model_id}")
        print(preset.positive_prompt)
        return

    if args.delete_model:
        print(f"deleted={service.delete_model_preset(config, args.delete_model)} model={args.delete_model}")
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

    if args.preflight and args.product and args.input_root:
        report = service.preflight(config, Path(args.input_root), args.product, selection=selection, max_jobs=args.max_jobs)
        print(service.format_preflight_report(report))
        return

    if args.readiness_check and args.product and args.input_root:
        report = service.readiness_check(config, Path(args.input_root), args.product, selection=selection)
        print(service.format_readiness_report(report))
        return

    if args.preflight and args.batch_root:
        report = service.preflight_batch(config, Path(args.batch_root), selection=selection)
        print(service.format_batch_preflight_report(report))
        return

    if args.product and args.input_root:
        summary = service.run(config, Path(args.input_root), args.product, selection=selection, max_jobs=args.max_jobs)
        print(f"single-run total={summary.total} succeeded={summary.succeeded} failed={summary.failed}")
        return

    if args.prepare_raw and args.prepared_root:
        bundle = service.prepare_inputs(Path(args.prepare_raw), Path(args.prepared_root))
        print(f"prepared {bundle.product_name} -> {bundle.input_root}")
        return

    if args.batch_root:
        summary = service.run_batch(config, Path(args.batch_root), selection=selection)
        print(service.format_batch_summary(summary))
        return

    parser.error("Use --ui, --init-workspace, --check-comfyui, --use-starter-workflow, --use-openai-image-workflow, --preflight, --readiness-check, --audit-outputs, --regenerate-review-items, --build-asset-libraries, or provide --product with --input-root, or provide --batch-root, or provide --prepare-raw with --prepared-root")


if __name__ == "__main__":
    main()
