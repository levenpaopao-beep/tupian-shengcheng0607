from __future__ import annotations

from datetime import datetime
import json
import os
from pathlib import Path
import shutil
from threading import Lock
import time
import uuid

REVIEW_TRASH_DIRNAME = "review_trash"
REVIEW_TRASH_FILES_DIRNAME = "files"
REVIEW_TRASH_MANIFEST_FILENAME = "manifest.json"
REVIEW_TRASH_RETENTION_HOURS = 36
REVIEW_TRASH_RETENTION_SECONDS = REVIEW_TRASH_RETENTION_HOURS * 3600

_TRASH_LOCK = Lock()


def review_trash_root(log_root: Path) -> Path:
    return Path(log_root).expanduser() / REVIEW_TRASH_DIRNAME


def review_trash_files_dir(log_root: Path) -> Path:
    return review_trash_root(log_root) / REVIEW_TRASH_FILES_DIRNAME


def review_trash_manifest_path(log_root: Path) -> Path:
    return review_trash_root(log_root) / REVIEW_TRASH_MANIFEST_FILENAME


def _write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp_path, path)


def _load_manifest_unlocked(log_root: Path) -> list[dict]:
    manifest_path = review_trash_manifest_path(log_root)
    if not manifest_path.exists():
        return []
    try:
        payload = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return []
    items = payload.get("items", []) if isinstance(payload, dict) else []
    return [entry for entry in items if isinstance(entry, dict) and str(entry.get("trash_id", "")).strip()]


def _save_manifest_unlocked(log_root: Path, items: list[dict]) -> None:
    payload = {
        "retention_hours": REVIEW_TRASH_RETENTION_HOURS,
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "items": items,
    }
    _write_json_atomic(review_trash_manifest_path(log_root), payload)


def _purge_expired_unlocked(log_root: Path, now_ts: float) -> dict[str, int]:
    entries = _load_manifest_unlocked(log_root)
    kept: list[dict] = []
    referenced_paths: set[str] = set()
    expired_count = 0
    missing_count = 0
    changed = False

    for entry in entries:
        trash_path_text = str(entry.get("trash_path", "")).strip()
        trash_path = Path(trash_path_text).expanduser() if trash_path_text else None
        try:
            expires_ts = float(entry.get("expires_ts", 0) or 0)
        except (TypeError, ValueError):
            expires_ts = 0.0
        if expires_ts <= now_ts:
            expired_count += 1
            changed = True
            if trash_path is not None:
                try:
                    trash_path.unlink(missing_ok=True)
                except OSError:
                    pass
            continue
        if trash_path is None or not trash_path.is_file():
            missing_count += 1
            changed = True
            continue
        kept.append(entry)
        referenced_paths.add(str(trash_path.resolve()))

    if changed:
        _save_manifest_unlocked(log_root, kept)

    orphan_count = 0
    files_dir = review_trash_files_dir(log_root)
    if files_dir.exists() and files_dir.is_dir():
        cutoff = now_ts - REVIEW_TRASH_RETENTION_SECONDS
        for candidate in files_dir.iterdir():
            if not candidate.is_file():
                continue
            try:
                resolved = str(candidate.resolve())
                if resolved in referenced_paths:
                    continue
                if candidate.stat().st_mtime <= cutoff:
                    candidate.unlink(missing_ok=True)
                    orphan_count += 1
            except OSError:
                continue

    return {
        "expired_count": expired_count,
        "missing_count": missing_count,
        "orphan_count": orphan_count,
        "remaining_count": len(kept),
    }


def purge_expired_review_trash(log_root: Path, *, now_ts: float | None = None) -> dict[str, int]:
    current_ts = time.time() if now_ts is None else float(now_ts)
    with _TRASH_LOCK:
        return _purge_expired_unlocked(log_root, current_ts)


def move_review_item_to_trash(
    log_root: Path,
    item: dict,
    *,
    deleted_by_user_id: int | None = None,
    deleted_by_username: str = "",
    operator_user_id: int | None = None,
    operator_username: str = "",
    downloaded_before_delete: bool = False,
    now_ts: float | None = None,
) -> dict | None:
    output_path_text = str(item.get("output_path", "")).strip()
    if not output_path_text:
        return None
    output_path = Path(output_path_text).expanduser()
    if not output_path.exists() or not output_path.is_file():
        return None

    current_ts = time.time() if now_ts is None else float(now_ts)
    expires_ts = current_ts + REVIEW_TRASH_RETENTION_SECONDS
    trash_id = f"trash-{uuid.uuid4().hex}"
    suffix = output_path.suffix.lower() if output_path.suffix else ".jpg"
    if len(suffix) > 10 or not suffix.startswith("."):
        suffix = ".jpg"

    files_dir = review_trash_files_dir(log_root)
    files_dir.mkdir(parents=True, exist_ok=True)
    trash_path = files_dir / f"{trash_id}{suffix}"

    # Keep a clean copy of the review manifest item without transient HTTP-only fields
    stored_item = dict(item)
    stored_item.pop("output_url", None)

    with _TRASH_LOCK:
        _purge_expired_unlocked(log_root, current_ts)
        shutil.move(str(output_path), str(trash_path))
        entry = {
            "trash_id": trash_id,
            "job_id": str(item.get("job_id", "")).strip(),
            "product_name": str(item.get("product_name", "")),
            "model_label": str(item.get("model_label", "") or item.get("model_id", "") or item.get("model_breed", "")),
            "model_breed": str(item.get("model_breed", "")),
            "scene_id": str(item.get("scene_id", "")),
            "view": str(item.get("view", "")),
            "deleted_at": datetime.fromtimestamp(current_ts).isoformat(timespec="seconds"),
            "deleted_ts": current_ts,
            "expires_at": datetime.fromtimestamp(expires_ts).isoformat(timespec="seconds"),
            "expires_ts": expires_ts,
            "deleted_by_user_id": deleted_by_user_id,
            "deleted_by_username": str(deleted_by_username or ""),
            "operator_user_id": operator_user_id,
            "operator_username": str(operator_username or ""),
            "downloaded_before_delete": bool(downloaded_before_delete),
            "original_output_path": str(output_path),
            "trash_path": str(trash_path),
            "item": stored_item,
        }
        entries = _load_manifest_unlocked(log_root)
        entries.insert(0, entry)
        _save_manifest_unlocked(log_root, entries)
        return entry


def list_review_trash_entries(
    log_root: Path,
    *,
    now_ts: float | None = None,
    purge: bool = True,
) -> list[dict]:
    current_ts = time.time() if now_ts is None else float(now_ts)
    with _TRASH_LOCK:
        if purge:
            _purge_expired_unlocked(log_root, current_ts)
        entries = _load_manifest_unlocked(log_root)
        result: list[dict] = []
        for entry in entries:
            try:
                expires_ts = float(entry.get("expires_ts", 0) or 0)
            except (TypeError, ValueError):
                expires_ts = 0.0
            if expires_ts <= current_ts:
                continue
            trash_path = Path(str(entry.get("trash_path", ""))).expanduser()
            if not trash_path.is_file():
                continue
            enriched = dict(entry)
            enriched["remaining_seconds"] = max(0, int(expires_ts - current_ts))
            result.append(enriched)
        result.sort(key=lambda row: float(row.get("deleted_ts", 0) or 0), reverse=True)
        return result


def get_review_trash_entry(
    log_root: Path,
    trash_id: str,
    *,
    now_ts: float | None = None,
) -> dict | None:
    target = str(trash_id or "").strip()
    if not target:
        return None
    for entry in list_review_trash_entries(log_root, now_ts=now_ts, purge=False):
        if str(entry.get("trash_id", "")) == target:
            return entry
    return None


def _non_colliding_restore_path(target: Path) -> Path:
    if not target.exists():
        return target
    stem = target.stem
    suffix = target.suffix
    parent = target.parent
    for idx in range(1, 1000):
        candidate = parent / f"{stem}-恢复{idx}{suffix}"
        if not candidate.exists():
            return candidate
    return parent / f"{stem}-恢复-{uuid.uuid4().hex[:6]}{suffix}"


def _touch_restored_path(target: Path) -> None:
    if target.is_dir():
        for root_dir, dirs, files in os.walk(target):
            root_path = Path(root_dir)
            for name in files:
                try:
                    os.utime(root_path / name, None)
                except OSError:
                    pass
            for name in dirs:
                try:
                    os.utime(root_path / name, None)
                except OSError:
                    pass
        try:
            os.utime(target, None)
        except OSError:
            pass
    elif target.exists():
        try:
            os.utime(target, None)
        except OSError:
            pass


def restore_review_trash_entry(
    log_root: Path,
    trash_id: str,
    *,
    now_ts: float | None = None,
) -> dict | None:
    target_id = str(trash_id or "").strip()
    if not target_id:
        return None
    current_ts = time.time() if now_ts is None else float(now_ts)
    with _TRASH_LOCK:
        _purge_expired_unlocked(log_root, current_ts)
        entries = _load_manifest_unlocked(log_root)
        match_index = -1
        for idx, entry in enumerate(entries):
            if str(entry.get("trash_id", "")) == target_id:
                match_index = idx
                break
        if match_index < 0:
            return None
        entry = entries[match_index]
        trash_path = Path(str(entry.get("trash_path", ""))).expanduser()
        if not trash_path.is_file():
            entries.pop(match_index)
            _save_manifest_unlocked(log_root, entries)
            return None
        original_path = Path(str(entry.get("original_output_path", ""))).expanduser()
        original_path.parent.mkdir(parents=True, exist_ok=True)
        destination = _non_colliding_restore_path(original_path)
        shutil.move(str(trash_path), str(destination))
        _touch_restored_path(destination)
        entries.pop(match_index)
        _save_manifest_unlocked(log_root, entries)

        restored_item = dict(entry.get("item") or {})
        restored_item["output_path"] = str(destination)
        return {
            "trash_id": target_id,
            "restored_path": str(destination),
            "item": restored_item,
            "entry": entry,
        }
