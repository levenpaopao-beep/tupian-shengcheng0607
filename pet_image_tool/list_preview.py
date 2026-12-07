"""列表专用小图：先由调用方完成原有权限检查，不改写原图、不创建磁盘缓存。"""
from io import BytesIO
from pathlib import Path
from threading import BoundedSemaphore
from PIL import Image, ImageOps, UnidentifiedImageError

# Bound simultaneous decode memory; do not let a screen of images decode at once.
_PREVIEW_SLOTS = BoundedSemaphore(2)
_PREVIEW_SIZE = (320, 320)


def send_list_preview(handler, path: Path) -> None:
    try:
        stat = path.stat()
        if not path.is_file():
            raise FileNotFoundError(path)
    except OSError:
        handler.send_error(404)
        return
    etag = f'"list-v1-{stat.st_mtime_ns:x}-{stat.st_size:x}"'
    # Private conditional reuse; authorization still runs before every request.
    if handler.headers.get('If-None-Match') == etag:
        handler.send_response(304)
        handler.send_header('ETag', etag)
        handler.send_header('Cache-Control', 'private, no-cache')
        handler.end_headers()
        return
    if not _PREVIEW_SLOTS.acquire(timeout=10):
        handler.send_error(503, 'Preview busy')
        return
    try:
        with Image.open(path) as original:
            original.draft('RGB', _PREVIEW_SIZE)
            original.thumbnail(_PREVIEW_SIZE, Image.Resampling.LANCZOS, reducing_gap=3.0)
            image = ImageOps.exif_transpose(original)
            if image.mode in ('RGBA', 'LA') or 'transparency' in image.info:
                rgba = image.convert('RGBA')
                background = Image.new('RGB', rgba.size, 'white')
                background.paste(rgba, mask=rgba.getchannel('A'))
                image = background
            else:
                image = image.convert('RGB')
            output = BytesIO()
            image.save(output, format='JPEG', quality=80)
            body = output.getvalue()
        after = path.stat()
        if (stat.st_mtime_ns, stat.st_size) != (after.st_mtime_ns, after.st_size):
            handler.send_error(409, 'Source changed')
            return
    except (OSError, ValueError, UnidentifiedImageError, Image.DecompressionBombError):
        handler.send_error(422, 'Preview unavailable')
        return
    finally:
        _PREVIEW_SLOTS.release()
    handler.send_response(200)
    handler.send_header('Content-Type', 'image/jpeg')
    handler.send_header('Content-Length', str(len(body)))
    handler.send_header('ETag', etag)
    handler.send_header('Cache-Control', 'private, no-cache')
    handler.end_headers()
    handler.wfile.write(body)
