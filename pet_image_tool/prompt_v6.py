from __future__ import annotations

import re

PROMPT_VERSION_LEGACY_KEY = "v5.1.5"
PROMPT_VERSION_V6_KEY = "v6.0"
PROMPT_VERSION_V63_KEY = "v6.3"
IMAGEGEN_PROMPT_VERSION_V6 = "series-scale-lock-v6.2-20261209"
IMAGEGEN_PROMPT_VERSION_V63 = "series-scale-lock-v6.3-20261231"

ALLOWED_PROMPT_VERSION_KEYS = (PROMPT_VERSION_LEGACY_KEY, PROMPT_VERSION_V6_KEY, PROMPT_VERSION_V63_KEY)


def normalize_prompt_version(value: object) -> str:
    raw = str(value or "").strip().lower()
    if raw in {
        "v6.3",
        "6.3",
        IMAGEGEN_PROMPT_VERSION_V63.lower(),
    }:
        return PROMPT_VERSION_V63_KEY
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
        "series-scale-lock-v6.2-20261209",
        IMAGEGEN_PROMPT_VERSION_V6.lower(),
    }:
        return PROMPT_VERSION_V6_KEY
    return PROMPT_VERSION_LEGACY_KEY


def prompt_version_label(value: object) -> str:
    raw = str(value or "").strip().lower()
    if raw in {"v6.3", "6.3", IMAGEGEN_PROMPT_VERSION_V63.lower()} or "v6.3" in raw:
        return "v6.3"
    if (
        raw in {"v6", "v6.0", "v6.1", "v6.2", "6.0", "6.1", "6.2", "natural-real-v6.0", "natural-real-v6.0-20261209", "series-scale-lock-v6.1-20261209", IMAGEGEN_PROMPT_VERSION_V6.lower()}
        or "v6.0" in raw
        or "v6.1" in raw
        or "v6.2" in raw
    ):
        return "v6.0"
    return "v5.1.5"


def is_v6_prompt_version(value: object) -> bool:
    return normalize_prompt_version(value) in {PROMPT_VERSION_V6_KEY, PROMPT_VERSION_V63_KEY}


def is_v63_prompt_version(value: object) -> bool:
    return normalize_prompt_version(value) == PROMPT_VERSION_V63_KEY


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
    prompt_version: str = PROMPT_VERSION_V63_KEY,
) -> str:
    """Build v6.0/v6.3 prompt: v6.3 applies anti-drift placement and generic garment wording; v6.0 preserves original layout for A/B comparison."""
    role_to_img = _role_image_map(reference_images)
    garment_img = role_to_img.get("current_worn_reference", "Image 2")
    scene_img = role_to_img.get("scene_background", "Image 3")
    species = _species_en(job)
    view = str(getattr(job, "view", "") or "front").strip().lower()

    base = legacy_prompt.strip()
    if base.startswith("Use case: product-mockup"):
        base = base[len("Use case: product-mockup"):].lstrip()

    if not is_v63_prompt_version(prompt_version):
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

    natural_realism_block = (
        "[5b. NATURAL REALISM, MULTI-PART GARMENT & SERIES SCALE]\n"
        f"Photograph a real, candid commercial ecommerce photo of a real {species} wearing pet apparel, shot on a 50mm camera lens with natural depth of field. "
        f"Ambient light, color bounce and shadow direction from {scene_img} must fall naturally across both the pet's matte fur strands and the garment fabric, with grounded paws and realistic soft contact shadows on the floor/surface. No studio cutout look or CG plastic smoothness.\n"
        f"Multi-part garment protection: preserve every distinct garment part and material that is visibly shown in {garment_img} (for example an attached hood, sherpa/fleece hood or collar, plush trim, cuffs, hem band or pom-pom) and add none that {garment_img} does not show. "
        f"NEVER delete a hood or fleece collar that is visibly present around the neck/shoulders in {garment_img}, NEVER mistake attached garment sherpa/fleece for the source pet's fur, and NEVER replace a sherpa/fleece hood's material with the main body fabric.\n"
        f"Series scale preference ({view} view): without changing the current_worn_reference pose or shooting angle, keep the dressed {species} centered with a similar camera distance across front, side and back, ideally occupying about 55%-65% of the frame height with breathing room on all four sides. Never change the pose or shooting angle just to hit this size."
    )

    if not base:
        return natural_realism_block
    # 放在第 6 段之前：第 2 段规定“越靠上越优先”，置顶会让构图偏好压过参考图分工（2026-12-31 修正）。
    marker = "[6. SCENE, LIGHTING AND COMPOSITION]"
    if marker in base:
        head, tail = base.split(marker, 1)
        return f"{head.rstrip()}\n{natural_realism_block}\n{marker}{tail}"
    return f"{base}\n\n{natural_realism_block}"


def append_series_scale_anchor(
    prompt: str,
    *,
    anchor_image_index: int,
    anchor_view: str = "front",
    garment_image_index: int = 2,
    target_view: str = "",
    prompt_version: str = PROMPT_VERSION_V63_KEY,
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
    if not is_v63_prompt_version(prompt_version):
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
    anchor_block = (
        f"\n\n[8. SERIES SCALE, CAMERA & LIGHTING RULER — {anchor_img}]\n"
        f"{anchor_img} = series_scale_ruler: the already-generated {anchor_view}-view image of this same shoot. "
        f"This is the only permitted exception to the rule against previous task images, and only as a ruler for camera distance, background scale, pet size and lighting. "
        f"{anchor_img} has zero authority over the garment, pet identity, pose, body angle or head turn: garment colors, materials, graphics and construction come only from {garment_img}; identity and anatomical proportions come only from Image 1.\n"
        f"1. {rotation_rule}\n"
        f"2. Camera distance & background lock: keep the same camera distance, focal length and background furniture/rug/floor size as {anchor_img}, while the viewing angle follows {garment_img}. Do NOT zoom in or move the camera closer.\n"
        f"3. Visual pet size lock: keep the pet's physical size on the floor/rug (head size, shoulder height, sitting height and body footprint relative to the background props) IDENTICAL to {anchor_img}.\n"
        f"4. Lighting lock: match the light direction, warmth, exposure and floor contact shadows of {anchor_img}. If the garment in {anchor_img} differs from {garment_img} in any way, ignore {anchor_img}'s garment completely and follow {garment_img}."
    )
    return (prompt or "").rstrip() + anchor_block
