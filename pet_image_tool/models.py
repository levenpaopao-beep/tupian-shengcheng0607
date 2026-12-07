from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path


@dataclass(slots=True)
class AppConfig:
    general_rules_path: Path
    pipeline_rules_path: Path
    product_data_path: Path
    model_library_path: Path
    scene_library_path: Path
    output_root: Path
    log_root: Path
    workflow_template_path: Path
    prompt_template_path: Path | None = None
    anchor_rules_path: Path | None = None


@dataclass(slots=True)
class CategoryRule:
    category: str
    subcategory: str
    preferred_breeds: list[str]
    banned_breeds: list[str]
    scene_names: list[str]
    constraints: str
    light_profiles: list[str] = field(default_factory=list)
    scene_elements: list[str] = field(default_factory=list)
    visual_style: str = ""
    focus: str = ""


@dataclass(slots=True)
class RuleSet:
    naming_pattern: str
    retry_limit: int
    dog_priority: list[str]
    allowed_cat_breeds: list[str]
    category_rules: dict[str, CategoryRule]


@dataclass(slots=True)
class ProductRecord:
    product_id: str
    product_name: str
    category: str
    subcategory: str
    style: str
    festival: str = ""
    raw_category: str = ""


@dataclass(slots=True)
class ModelAsset:
    model_id: str
    species: str
    breed: str
    label: str
    root: Path
    reference_image: Path
    thumbnail_image: Path | None = None
    view_images: dict[str, Path] = field(default_factory=dict)
    prompt: str = ""
    style_constraints: str = ""
    positive_prompt: str = ""
    negative_prompt: str = ""
    enabled: bool = True


@dataclass(slots=True)
class SceneAsset:
    scene_id: str
    label: str
    root: Path
    background_image: Path
    prompt: str = ""
    style_constraints: str = ""
    category: str = ""
    note: str = ""
    positive_prompt: str = ""
    negative_prompt: str = ""
    default_model_breed: str = ""
    enabled: bool = True
    variants: list[Path] = field(default_factory=list)


@dataclass(slots=True)
class AssetIndex:
    models_by_breed: dict[str, list[ModelAsset]]
    scenes_by_name: dict[str, SceneAsset]
    input_images: dict[str, Path]


@dataclass(slots=True)
class ValidationResult:
    passed: bool
    reasons: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class DeliveryPackageValidationReport:
    package_root: Path
    passed: bool
    item_count: int
    file_count: int
    issues: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(slots=True)
class RenderJob:
    job_id: str
    product_id: str
    product_name: str
    category: str
    subcategory: str
    scene_id: str
    model_id: str
    model_species: str
    model_breed: str
    view: str
    input_images: dict[str, Path]
    locked_params: dict[str, str]
    output_path: Path


@dataclass(slots=True)
class RenderSelection:
    model_breed: str = ""
    model_breeds: list[str] = field(default_factory=list)
    scene_names: list[str] = field(default_factory=list)
    allow_scene_aliases: bool = False


@dataclass(slots=True)
class RenderResult:
    status: str
    output_files: list[Path]
    error_code: str = ""
    error_message: str = ""


@dataclass(slots=True)
class BatchRunSummary:
    total: int
    succeeded: int
    failed: int
    log_path: Path


@dataclass(slots=True)
class ProductBatchItemSummary:
    product_name: str
    input_root: Path
    job_summary: BatchRunSummary | None = None
    error_message: str = ""


@dataclass(slots=True)
class BatchProductRunSummary:
    products_total: int
    products_succeeded: int
    products_failed: int
    item_summaries: list[ProductBatchItemSummary]


@dataclass(slots=True)
class PreflightIssue:
    code: str
    message: str


@dataclass(slots=True)
class PreflightReport:
    product_ref: str
    input_root: Path
    passed: bool
    job_count: int
    views: list[str] = field(default_factory=list)
    scenes: list[str] = field(default_factory=list)
    model_breeds: list[str] = field(default_factory=list)
    issues: list[PreflightIssue] = field(default_factory=list)


@dataclass(slots=True)
class BatchPreflightReport:
    total: int
    passed: int
    failed: int
    reports: list[PreflightReport]


@dataclass(slots=True)
class ReadinessReport:
    ready: bool
    engine_mode: str
    workflow_template_path: Path
    input_root: Path
    product_ref: str
    job_count: int
    model_asset_count: int
    scene_asset_count: int
    issues: list[PreflightIssue] = field(default_factory=list)


@dataclass(slots=True)
class SelectionOptions:
    model_breeds: list[str]
    scenes: list[str]


@dataclass(slots=True)
class OutputAuditItem:
    job_id: str
    product_name: str
    scene_id: str
    model_breed: str
    model_id: str
    view: str
    output_path: Path
    input_root: Path
    run_status: str
    width: int = 0
    height: int = 0
    product_similarity_score: float = 0.0
    detected_subject: str = ""
    detected_view: str = ""
    view_confidence: float = 0.0
    subject_confidence: float = 0.0
    issues: list[str] = field(default_factory=list)
    review_status: str = "needs_regeneration"
    manual_status: str = ""


@dataclass(slots=True)
class OutputAuditReport:
    passed: bool
    total: int
    ready_for_review: int
    needs_regeneration: int
    manifest_path: Path
    items: list[OutputAuditItem]


@dataclass(slots=True)
class ReviewRegenerationPlanItem:
    job_id: str
    product_name: str
    model_breed: str
    scene_id: str
    view: str
    input_root: Path
    output_path: Path
    review_status: str
    issues: list[str] = field(default_factory=list)


@dataclass(slots=True)
class ReviewRegenerationPlan:
    total: int
    include_auto_failed: bool
    items: list[ReviewRegenerationPlanItem]


@dataclass(slots=True)
class AssetPromptLibraryBuildResult:
    model_library_path: Path
    scene_library_path: Path
    models_total: int
    scenes_total: int
    models_added: int
    scenes_added: int
