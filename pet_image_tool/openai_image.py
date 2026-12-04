"""OpenAI reference-image generation with explicit, non-retrying requests."""
from __future__ import annotations

import json
import base64
from io import BytesIO
from PIL import Image
import http.client
import ipaddress
import re
import socket
from urllib.parse import urlsplit, urlunsplit
import secrets
from dataclasses import dataclass, field
from pathlib import Path
from urllib import error as urlerror, request

from .ark_image import ArkImageRequestError, _compressed_image_bytes, _request_id

DEFAULT_OPENAI_IMAGE_MODEL = "gpt-image-2"
DEFAULT_OPENAI_BASE_URL = "https://api.openai.com/v1"
OPENAI_IMAGE_ENDPOINT = DEFAULT_OPENAI_BASE_URL + "/images/edits"
OPENAI_IMAGE_TIMEOUT_SECONDS = 15 * 60


def _https_url(value: str) -> str:
    try:
        parsed = urlsplit(value.strip())
        host = parsed.hostname or ""
        port = parsed.port
        if parsed.scheme != "https" or not host or parsed.username or parsed.password or parsed.fragment:
            raise ValueError
        host = host.encode("idna").decode("ascii").lower()
        if host == "localhost" or host.endswith((".localhost", ".local")):
            raise ValueError
        try:
            address = ipaddress.ip_address(host)
        except ValueError:
            if not re.fullmatch(r"[a-z0-9.-]+", host) or "." not in host:
                raise ValueError
        else:
            if not address.is_global:
                raise ValueError
        if port is not None and not 1 <= port <= 65535:
            raise ValueError
        netloc = f"[{host}]" if ":" in host else host
        if port and port != 443:
            netloc += f":{port}"
        return urlunsplit(("https", netloc, parsed.path, parsed.query, ""))
    except (TypeError, ValueError, UnicodeError):
        raise ValueError("请填写有效的公网 HTTPS 接口地址。") from None


def normalize_openai_base_url(value: str = "") -> str:
    normalized = _https_url(value or DEFAULT_OPENAI_BASE_URL)
    parsed = urlsplit(normalized)
    path = parsed.path.rstrip("/") or "/v1"
    if parsed.query or not re.fullmatch(r"(?:/[A-Za-z0-9._~-]+)+", path) or any(part in {".", ".."} for part in path.split("/")) or path.endswith(("/images/edits", "/models")):
        raise ValueError("请填写接口根地址，例如 https://api.openai.com/v1。")
    return urlunsplit((parsed.scheme, parsed.netloc, path, "", ""))


def openai_images_endpoint(base_url: str = "") -> str:
    return normalize_openai_base_url(base_url) + "/images/edits"


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def connect(self) -> None:
        # Resolve once, reject every non-public address, and connect to that IP
        # while preserving the original hostname for TLS/SNI verification.
        addresses = socket.getaddrinfo(self.host, self.port, type=socket.SOCK_STREAM)
        if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
            raise ValueError("接口地址不能指向服务器内网。")
        self.sock = socket.create_connection(addresses[0][4][:2], self.timeout, self.source_address)
        self.sock = self._context.wrap_socket(self.sock, server_hostname=self.host)


class _SafeHTTPSHandler(request.HTTPSHandler):
    def https_open(self, req):
        return self.do_open(_PinnedHTTPSConnection, req, context=self._context, check_hostname=self._check_hostname)


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _provider_urlopen(req, *, timeout: float):
    _https_url(req.full_url)
    req.add_header("User-Agent", "PETCIRCLE-ImageTool/1.0")
    # A configured public endpoint must not forward keys through redirects or
    # reach internal services through proxy environment variables.
    return request.build_opener(request.ProxyHandler({}), _SafeHTTPSHandler(), _NoRedirect()).open(req, timeout=timeout)

@dataclass(slots=True)
class OpenAIImageResult:
    output_path: Path
    request_id: str
    generated_images: int
    usage: dict = field(default_factory=dict)


def openai_image_size(size: str) -> str:
    try:
        width, height = [int(x) for x in size.split("x")]
        if width <= 0 or height <= 0 or not 1 / 3 <= width / height <= 3:
            raise ValueError
    except (TypeError, ValueError):
        raise ValueError("请选择有效的出图比例。") from None
    return f"{width}x{height}"


def build_openai_request(model: str, prompt: str, size: str, reference_images: list[Path]) -> tuple[bytes, str]:
    if not reference_images or len(reference_images) > 16:
        raise ValueError("参考图片数量应为 1 至 16 张。")
    if not prompt.strip() or len(prompt) > 32000:
        raise ValueError("出图提示词为空或过长，请调整后再生成。")
    boundary = "pet-image-" + secrets.token_hex(16)
    chunks = []
    fields = {"model": model, "prompt": prompt, "size": openai_image_size(size), "quality": "high", "n": "1", "output_format": "jpeg"}
    for key, value in fields.items():
        chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode())
    for index, path in enumerate(reference_images):
        data, mime = _compressed_image_bytes(path)
        chunks.append(f'--{boundary}\r\nContent-Disposition: form-data; name="image[]"; filename="reference-{index}.jpg"\r\nContent-Type: {mime}\r\n\r\n'.encode() + data + b"\r\n")
    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _save_openai_original(image_bytes: bytes, output_path: Path) -> Path:
    # Validate decodability, then keep provider bytes without resizing/re-encoding.
    with Image.open(BytesIO(image_bytes)) as image:
        image.verify()
    with Image.open(BytesIO(image_bytes)) as image:
        image.load()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_bytes(image_bytes)
    return output_path


def generate_openai_image(config, prompt: str, reference_images: list[Path], output_path: Path) -> OpenAIImageResult:
    if not config.api_key.strip():
        raise ValueError("当前账号未配置 OpenAI 密钥。")
    body, content_type = build_openai_request(config.model, prompt, config.size, reference_images)
    endpoint = str(config.endpoint or OPENAI_IMAGE_ENDPOINT)
    if not endpoint.endswith("/images/edits"):
        raise ValueError("图片接口配置无效，请重新保存接口地址。")
    endpoint = openai_images_endpoint(endpoint[:-len("/images/edits")])
    req = request.Request(endpoint, data=body, headers={"Authorization": f"Bearer {config.api_key}", "Content-Type": content_type}, method="POST")
    try:
        with _provider_urlopen(req, timeout=OPENAI_IMAGE_TIMEOUT_SECONDS) as response:
            payload = json.loads(response.read().decode("utf-8"))
            request_id = _request_id(response.headers, payload)
    except urlerror.HTTPError as exc:
        # Do not include response bodies or credentials in user-facing errors.
        raise ArkImageRequestError("OpenAI 未完成生成，请检查密钥、模型权限或账户额度。", request_id=_request_id(exc.headers, {}), status_code=exc.code, uncertain_charge=exc.code not in {400,401,403,404,422}) from exc
    except (urlerror.URLError, TimeoutError, OSError) as exc:
        raise ArkImageRequestError("OpenAI 返回中断，是否收费待确认；请勿直接重复提交。", uncertain_charge=True) from exc
    try:
        image_payload = (payload.get("data") or [{}])[0]
        if image_payload.get("b64_json"):
            saved = _save_openai_original(base64.b64decode(str(image_payload["b64_json"]), validate=True), output_path)
        elif image_payload.get("url"):
            download = request.Request(_https_url(str(image_payload["url"])))
            with _provider_urlopen(download, timeout=60) as response:
                image_bytes = response.read()
            output_path.parent.mkdir(parents=True, exist_ok=True)
            saved = _save_openai_original(image_bytes, output_path)
        else:
            raise ValueError("图片接口未返回图片。")
    except Exception as exc:
        raise ArkImageRequestError("OpenAI 已返回，但图片保存失败，请联系管理员核对。", request_id=request_id, uncertain_charge=True) from exc
    return OpenAIImageResult(saved, request_id, len(payload.get("data") or []) or 1, payload.get("usage") or {})


def validate_openai_api_key(api_key: str, base_url: str = DEFAULT_OPENAI_BASE_URL) -> dict:
    key = api_key.strip()
    if len(key) < 12 or any(c.isspace() for c in key):
        return {"ok": False, "status": "invalid_key", "message": "请填写完整的 OpenAI 密钥。"}
    try:
        base_url = normalize_openai_base_url(base_url)
    except ValueError as exc:
        return {"ok": False, "status": "invalid_url", "message": str(exc)}
    def query(path):
        req = request.Request(base_url + path, headers={"Authorization": f"Bearer {key}"}, method="GET")
        with _provider_urlopen(req, timeout=12) as response:
            return json.loads(response.read())
    try:
        try:
            payload = query("/models/" + DEFAULT_OPENAI_IMAGE_MODEL)
        except urlerror.HTTPError as exc:
            if exc.code not in {404, 405}:
                raise
            payload = None
        except (ValueError, AttributeError):
            payload = None
        if not isinstance(payload, dict) or payload.get("id") != DEFAULT_OPENAI_IMAGE_MODEL:
            payload = query("/models")
            if not isinstance(payload, dict) or not any(isinstance(row, dict) and row.get("id") == DEFAULT_OPENAI_IMAGE_MODEL for row in payload.get("data", [])):
                return {"ok": False, "status": "model_unavailable", "message": "这个接口没有提供当前图片模型，请联系接口服务商确认。"}
        return {"ok": True, "status": "verified", "message": "地址和密钥校验通过，图片模型可访问。"}
    except urlerror.HTTPError as exc:
        if exc.code == 403 and "json" not in str(exc.headers.get("Content-Type", "")).lower():
            return {"ok": False, "status": "access_denied", "message": "接口拒绝了服务器访问，请联系接口服务商确认访问限制。"}
        if exc.code in {301, 302, 303, 307, 308}:
            message = "接口要求跳转，请填写最终接口地址。"
        elif exc.code in {401, 403}:
            message = "这个地址不接受当前密钥，或没有模型访问权限。"
        elif exc.code == 404:
            message = "接口地址或模型查询接口不可用，请联系接口服务商确认。"
        else:
            message = "接口暂时不可用，地址和密钥未保存，请稍后重试。"
        return {"ok": False, "status": "invalid_key", "message": message}
    except (urlerror.URLError, TimeoutError, OSError, ValueError, AttributeError):
        return {"ok": False, "status": "network_error", "message": "暂时无法校验这个接口，地址和密钥未保存，请检查后重试。"}
