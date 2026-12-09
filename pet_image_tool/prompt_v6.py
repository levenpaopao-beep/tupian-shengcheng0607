from __future__ import annotations

import re

PROMPT_VERSION_LEGACY_KEY = "v5.1.5"
PROMPT_VERSION_V6_KEY = "v6.0"
IMAGEGEN_PROMPT_VERSION_V6 = "series-scale-lock-v6.2-20261209"

ALLOWED_PROMPT_VERSION_KEYS = (PROMPT_VERSION_LEGACY_KEY, PROMPT_VERSION_V6_KEY)


def normalize_prompt_version(value: object) -> str:
    raw = str(value or "").strip().lower()
    if raw in {
        "v6",
        "v6.0",
        "v6.1",
        "v6.2",
        "6.0",
        "6.1",
        "6.2",
        "natural-real-v6.0",
        "natural-real-v6.0-20261209",
        "series-scale-lock-v6.1-20261209",
        IMAGEGEN_PROMPT_VERSION_V6.lower(),
    }:
        return PROMPT_VERSION_V6_KEY
    return PROMPT_VERSION_LEGACY_KEY


def prompt_version_label(value: object) -> str:
    raw = str(value or "").strip().lower()
    if (
        raw in {"v6", "v6.0", "v6.1", "v6.2", "6.0", "6.1", "6.2", "natural-real-v6.0", "natural-real-v6.0-20261209", "series-scale-lock-v6.1-20261209", IMAGEGEN_PROMPT_VERSION_V6.lower()}
        or "v6.0" in raw
        or "v6.1" in raw
        or "v6.2" in raw
    ):
        return "v6.0"
    return "v5.1.5"


def is_v6_prompt_version(value: object) -> bool:
    return normalize_prompt_version(value) == PROMPT_VERSION_V6_KEY


def _clean_text(value: object) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _species_en(job) -> str:
    species = str(getattr(job, "model_species", "") or "").strip().lower()
    return "cat" if species == "cat" else "dog"


def _role_image_map(reference_images: list[dict]) -> dict[str, str]:
    role_to_img: dict[str, str] = {}
    for index, item in enumerate((item for item in reference_images if item.get("path")), start=1):
        role = str(item.get("role", "")).strip()
        if role:
            role_to_img[role] = f"Image {index}"
    return role_to_img


def build_v6_prompt(
    job,
    reference_images: list[dict],
    correction_prompt: str = "",
    output_spec: dict | None = None,
    *,
    legacy_prompt: str = "",
) -> str:
    """Build v6.1 prompt: preserves proven v5.1.5 garment/material/hood consistency, upgrades natural lighting realism, and prepares series-scale lock."""
    role_to_img = _role_image_map(reference_images)
    garment_img = role_to_img.get("current_worn_reference", "Image 2")
    scene_img = role_to_img.get("scene_background", "Image 3")
    species = _species_en(job)
    view = str(getattr(job, "view", "") or "front").strip().lower()

    base = legacy_prompt.strip()
    if base.startswith("Use case: product-mockup"):
        base = base[len("Use case: product-mockup"):].lstrip()

    natural_realism_header = (
        "[0. NATURAL REALISM, MULTI-PART GARMENT & SERIES SCALE ANCHOR]\n"
        f"Photograph a real, candid commercial ecommerce photo of a real {species} wearing pet apparel, shot on a 50mm camera lens with natural depth of field. "
        f"Ambient light, color bounce and shadow direction from {scene_img} must fall naturally across both the pet's matte fur strands and the garment fabric, with grounded paws and realistic soft contact shadows on the floor/surface. No studio cutout look or CG plastic smoothness.\n"
        f"Multi-part garment & white-fleece protection: preserve EVERY distinct garment part and material exactly as visibly shown in {garment_img} (including any attached hood, white sherpa/fleece hood, plush trim, fur collar, cuffs, hem band or pom-pom). "
        f"NEVER delete a hood or fleece collar that is visibly present around the neck/shoulders in {garment_img}, NEVER mistake attached white garment sherpa/fleece for the source pet's fur, and NEVER replace a sherpa/fleece hood's material with the main body's striped or knit fabric.\n"
        f"Fixed camera & scale discipline ({view} view): keep the dressed {species} centered on the floor/surface occupying a consistent ~55%-65% of the frame height with steady camera distance and breathing room on all four sides, so front, side and back views of this same pet stay the exact same visual size relative to the scene."
    )

    if not base:
        return natural_realism_header
    return f"{natural_realism_header}\n\n{base}"


def append_series_scale_anchor(
    prompt: str,
    *,
    anchor_image_index: int,
    anchor_view: str = "front",
    garment_image_index: int = 2,
    target_view: str = "",
) -> str:
    """Append hard visual scale, camera, lighting and garment consistency lock referencing the finished anchor image without copying its pose/angle."""
    anchor_img = f"Image {anchor_image_index}"
    garment_img = f"Image {garment_image_index}"
    view_norm = str(target_view or "").strip().lower()
    if view_norm == "side":
        rotation_rule = (
            f"CRITICAL ANGLE SEPARATION (TRUE SIDE PROFILE): NEVER copy {anchor_img}'s front-facing torso or three-quarter chest pose. "
            f"The pet MUST clearly rotate into a distinct full side profile matching {garment_img} (showing the full side torso, flank, side sleeve, side hem, side hood profile and profile head) — unmistakably different from {anchor_img}'s angle."
        )
    elif view_norm == "back":
        rotation_rule = (
            f"CRITICAL ANGLE SEPARATION (TRUE BACK VIEW): NEVER copy {anchor_img}'s front-facing pose. "
            f"The pet MUST clearly face away from the camera matching {garment_img} (showing the full rear back panel, hood back, spine line and rear hem) — unmistakably different from {anchor_img}'s angle."
        )
    else:
        rotation_rule = (
            f"CRITICAL ANGLE SEPARATION: NEVER copy {anchor_img}'s pose or facing angle; follow the exact body orientation and viewing angle shown in {garment_img}."
        )
    anchor_block = (
        f"\n\n[8. SERIES SCALE, CAMERA, LIGHTING & GARMENT LOCK — {anchor_img}]\n"
        f"{anchor_img} is the already-photographed {anchor_view}-view photo from this exact same shoot. "
        f"Use {anchor_img} ONLY as a camera-distance, background-scale, pet-size, lighting and garment-material ruler — NEVER copy {anchor_img}'s pose, body angle or head turn.\n"
        f"1. {rotation_rule}\n"
        f"2. Camera & background lock: keep the EXACT same camera distance, focal length, eye-level height, and background furniture/rug/floor size and framing as {anchor_img}. Do NOT zoom in or move the camera closer.\n"
        f"3. Visual pet size lock: keep the pet's physical size on the floor/rug (head size, shoulder height, sitting height and body footprint relative to the background props) IDENTICAL to {anchor_img}.\n"
        f"4. Lighting & garment lock: match the exact light direction, warmth, exposure, floor contact shadows, and garment materials/colors of {anchor_img} and {garment_img} (keep any white sherpa/fleece hood, cuffs, hem and striped/knit body distinct and unchanged)."
    )
    return (prompt or "").rstrip() + anchor_block
