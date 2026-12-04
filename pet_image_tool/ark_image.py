from __future__ import annotations

import base64
from dataclasses import dataclass
import json
import mimetypes
import uuid
from io import BytesIO
from pathlib import Path
from urllib import error as urlerror, request

from PIL import Image


MAX_REFERENCE_IMAGE_EDGE = 1536
REFERENCE_IMAGE_QUALITY = 86
DEFAULT_ARK_IMAGE_SIZE = "2048x2048"


@dataclass(slots=True)
class ArkImageConfig:
    endpoint: str
    model: str
    api_key: str
    size: str = DEFAULT_ARK_IMAGE_SIZE
    timeout_seconds: float = 180.0
    watermark: bool = False


@dataclass(slots=True)
class ArkImageResult:
    output_path: Path
    request_id: str
    generated_images: int


class ArkImageRequestError(RuntimeError):
    def __init__(self, message: str, *, request_id: str = "", status_code: int | None = None, uncertain_charge: bool = True) -> None:
        super().__init__(message)
        self.request_id = request_id
        self.status_code = status_code
        self.uncertain_charge = uncertain_charge


class ImageSizeMismatchError(ArkImageRequestError):
    def __init__(self, expected: tuple[int, int], actual: tuple[int, int], evidence_path: Path) -> None:
        super().__init__(
            f"图片尺寸不符：所选 {expected[0]}×{expected[1]}，实际 {actual[0]}×{actual[1]}；未计入成功，请联系管理员核查。",
            uncertain_charge=True,
        )
        self.validation = {"status": "size_mismatch", "expected": list(expected),
                           "actual": list(actual), "evidence_path": str(evidence_path)}


def validate_ark_image_config(config: ArkImageConfig) -> str:
    if not config.api_key.strip():
        return "ARK_API_KEY is not set"
    if not config.model.strip():
        return "Ark image model is not configured"
    if not config.endpoint.strip():
        return "Ark image endpoint is not configured"
    return ""


def build_ark_image_request(config: ArkImageConfig, prompt: str, reference_images: list[Path]) -> dict:
    if config.model == "doubao-seedream-5-5-261028" and len(reference_images) > 10:
        raise ValueError("Seedream 5.5 最多支持 10 张参考图，请减少参考素材后重新建立任务。")
    return {
        "model": config.model,
        "prompt": prompt,
        "size": config.size,
        "watermark": config.watermark,
        "image": [_image_data_url(path) for path in reference_images],
    }


def generate_ark_image(
    config: ArkImageConfig,
    prompt: str,
    reference_images: list[Path],
    output_path: Path,
) -> ArkImageResult:
    error = validate_ark_image_config(config)
    if error:
        raise ValueError(error)
    payload = build_ark_image_request(config, prompt, reference_images)
    req = request.Request(
        config.endpoint,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {config.api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=config.timeout_seconds) as response:
            response_payload = json.loads(response.read().decode("utf-8"))
            request_id = _request_id(response.headers, response_payload)
    except urlerror.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace").strip()
        request_id = _request_id(exc.headers, _json_payload(detail))
        confirmed_no_charge = int(exc.code) in {400, 401, 403, 404, 422}
        raise ArkImageRequestError(
            f"Ark image request failed: HTTP {exc.code} {exc.reason}. {detail}",
            request_id=request_id,
            status_code=int(exc.code),
            uncertain_charge=not confirmed_no_charge,
        ) from exc
    except (urlerror.URLError, TimeoutError, OSError) as exc:
        raise ArkImageRequestError(f"Ark image request did not return completely: {exc}", uncertain_charge=True) from exc
    try:
        saved_path = save_ark_image_response(response_payload, output_path, expected_size=config.size)
    except ImageSizeMismatchError as exc:
        exc.request_id = request_id
        raise
    except Exception as exc:  # noqa: BLE001
        raise ArkImageRequestError(
            f"Ark image response could not be saved: {exc}",
            request_id=request_id,
            uncertain_charge=True,
        ) from exc
    generated_images = _generated_images(response_payload)
    return ArkImageResult(output_path=saved_path, request_id=request_id, generated_images=generated_images)


def _generated_images(payload: dict) -> int:
    usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
    try:
        count = int(usage.get("generated_images") or 0)
    except (TypeError, ValueError):
        count = 0
    if count > 0:
        return count
    data = payload.get("data")
    return len(data) if isinstance(data, list) and data else 1


def _request_id(headers, payload: dict) -> str:
    for key in ("x-request-id", "x-tt-logid", "x-bce-request-id", "request-id"):
        value = headers.get(key) if headers is not None else None
        if value:
            return str(value)
    for key in ("request_id", "requestId", "id"):
        value = payload.get(key)
        if value:
            return str(value)
    return ""


def _json_payload(text: str) -> dict:
    try:
        payload = json.loads(text)
    except (TypeError, ValueError):
        return {}
    return payload if isinstance(payload, dict) else {}


def save_ark_image_response(payload: dict, output_path: Path, *, expected_size: str | None = None) -> Path:
    image_payload = (payload.get("data") or [{}])[0]
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if image_payload.get("b64_json"):
        _write_output_image(base64.b64decode(str(image_payload["b64_json"])), output_path, expected_size=expected_size)
        return output_path
    if image_payload.get("url"):
        with request.urlopen(str(image_payload["url"]), timeout=60) as response:
            _write_output_image(response.read(), output_path, expected_size=expected_size)
        return output_path
    raise ValueError("Ark image response missing b64_json/url")


def _write_output_image(image_bytes: bytes, output_path: Path, *, expected_size: str | None = None) -> None:
    # Validate original pixels before creating a normal deliverable; never resize to pass.
    if expected_size:
        expected = tuple(int(value) for value in expected_size.split("x"))
        with Image.open(BytesIO(image_bytes)) as image:
            image.load()
            actual = image.size
        if actual != expected:
            evidence_dir = output_path.parent / "_size_mismatch"
            evidence_dir.mkdir(parents=True, exist_ok=True)
            evidence_path = evidence_dir / f"{output_path.stem}-{uuid.uuid4().hex}.bin"
            with evidence_path.open("xb") as evidence:
                evidence.write(image_bytes)
            raise ImageSizeMismatchError(expected, actual, evidence_path)
    if output_path.suffix.lower() not in {".jpg", ".jpeg"}:
        output_path.write_bytes(image_bytes)
        return
    with Image.open(BytesIO(image_bytes)) as image:
        rgb_image = image.convert("RGB")
        rgb_image.save(output_path, format="JPEG", quality=95, optimize=True)


def _image_data_url(path: Path) -> str:
    image_bytes, content_type = _compressed_image_bytes(path)
    encoded = base64.b64encode(image_bytes).decode("ascii")
    return f"data:{content_type};base64,{encoded}"


def _compressed_image_bytes(path: Path) -> tuple[bytes, str]:
    try:
        with Image.open(path) as image:
            image = image.convert("RGB")
            image.thumbnail((MAX_REFERENCE_IMAGE_EDGE, MAX_REFERENCE_IMAGE_EDGE))
            buffer = BytesIO()
            image.save(buffer, format="JPEG", quality=REFERENCE_IMAGE_QUALITY, optimize=True)
            return buffer.getvalue(), "image/jpeg"
    except Exception:  # noqa: BLE001
        content_type = mimetypes.guess_type(path.name)[0] or "image/png"
        return path.read_bytes(), content_type
