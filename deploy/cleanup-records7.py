import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, "/opt/pet-image-tool/current")

ROOT = Path("/opt/pet-image-tool")
TASKS_DIR = ROOT / "logs/imagegen_tasks"
MANIFEST = ROOT / "logs/review_manifest.json"
REVIEW_TRASH_MANIFEST = ROOT / "logs/review_trash/manifest.json"
ARCHIVE = ROOT / "logs/imagegen_billing_archive"
OUTPUTS_ROOT = ROOT / "outputs"
PREPARED_ROOT = ROOT / "web_prepared_inputs"
WEB_UPLOADS_ROOT = ROOT / "logs/web_uploads"
BACKUPS_ROOT = ROOT / "backups"
CLEANUP_PAUSED_FILES = (
    BACKUPS_ROOT / "cleanup_paused",
    ROOT / "logs/cleanup_paused",
)
RETENTION_DAYS = 7


def _cleanup_pause_reason() -> str | None:
    for flag_path in CLEANUP_PAUSED_FILES:
        if not flag_path.exists():
            continue
        try:
            text = flag_path.read_text(encoding="utf-8").strip()
        except OSError:
            return f"paused_flag_unreadable:{flag_path}"
        if text:
            try:
                parsed = json.loads(text)
                if isinstance(parsed, dict):
                    if parsed.get("paused") is False:
                        continue
                    reason = str(parsed.get("reason") or "").strip()
                    if reason:
                        return reason
            except ValueError:
                return text
        return f"paused_flag:{flag_path}"
    return None


def _parse_date(text):
    try:
        return datetime.fromisoformat(str(text)).replace(tzinfo=None)
    except (ValueError, TypeError):
        return None


def _dated_id(text):
    m = re.search(r"(20\d{6})-\d{6}-", str(text))
    return datetime.strptime(m[1], "%Y%m%d") if m else None


def _atomic(path: Path, payload: dict):
    tmp = path.with_suffix(path.suffix + ".retention-tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def _is_inside(path: Path, parent: Path) -> bool:
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def _protected_review_trash_targets(now_ts: float | None = None) -> tuple[set[str], list[Path]]:
    if not REVIEW_TRASH_MANIFEST.is_file():
        return set(), []
    try:
        payload = json.loads(REVIEW_TRASH_MANIFEST.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set(), []
    items = payload.get("items", []) if isinstance(payload, dict) else []
    current_ts = datetime.now().timestamp() if now_ts is None else float(now_ts)
    protected_task_ids: set[str] = set()
    protected_output_paths: list[Path] = []
    for entry in items:
        if not isinstance(entry, dict):
            continue
        try:
            expires_ts = float(entry.get("expires_ts", 0) or 0)
        except (TypeError, ValueError):
            expires_ts = 0.0
        trash_path_text = str(entry.get("trash_path", "")).strip()
        trash_exists = bool(trash_path_text and Path(trash_path_text).expanduser().is_file())
        if expires_ts <= current_ts and not trash_exists:
            continue
        item = entry.get("item") if isinstance(entry.get("item"), dict) else {}
        for candidate in (entry.get("task_id"), item.get("task_id"), item.get("product_name")):
            text = str(candidate or "").strip()
            if text:
                protected_task_ids.add(text)
        gen_pkg = str(item.get("generation_package_path") or "").strip()
        if gen_pkg:
            stem = Path(gen_pkg).stem.strip()
            if stem:
                protected_task_ids.add(stem)
        for out_candidate in (entry.get("original_output_path"), item.get("output_path")):
            out_text = str(out_candidate or "").strip()
            if out_text:
                protected_output_paths.append(Path(out_text).expanduser())
    return protected_task_ids, protected_output_paths


def main():
    cutoff = datetime.now() - timedelta(days=RETENTION_DAYS)
    protected_task_ids, protected_output_paths = _protected_review_trash_targets()
    records = []
    for p in TASKS_DIR.glob("*.json"):
        if p.name.endswith(".ark_result.json"):
            continue
        r = json.loads(p.read_text(encoding="utf-8"))
        records.append((p, r))

    active = [p.name for p, r in records if r.get("status", {}).get("backend_running")]
    if active:
        print(json.dumps({"skipped": "active_tasks", "count": len(active)}))
        return

    def is_protected_task(p: Path, r: dict) -> bool:
        task_id = str(r.get("task_id") or p.stem).strip()
        if task_id in protected_task_ids or p.stem in protected_task_ids:
            return True
        out_root = str(r.get("output_root") or "").strip()
        if out_root:
            out_p = Path(out_root)
            if any(_is_inside(orig_p, out_p) for orig_p in protected_output_paths):
                return True
        return False

    old = [
        (p, r)
        for p, r in records
        if (_parse_date(r.get("created_at")) or _dated_id(p.name) or datetime.now()) < cutoff
        and not is_protected_task(p, r)
    ]

    payload = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.is_file() else {"items": []}
    items = payload.get("items", [])

    def expired(item):
        text = str(item.get("output_path", ""))
        d = _parse_date(item.get("created_at")) or _dated_id(text)
        return bool(d and d < cutoff)

    removed = [x for x in items if expired(x)]
    retained = [x for x in items if not expired(x)]

    expired_output_dirs = []
    for p, r in old:
        if is_protected_task(p, r):
            continue
        out_root = str(r.get("output_root") or "").strip()
        if out_root:
            out_p = Path(out_root)
            if (
                out_p.exists()
                and out_p.is_dir()
                and _is_inside(out_p, OUTPUTS_ROOT)
                and out_p.resolve() != OUTPUTS_ROOT.resolve()
                and not any(_is_inside(orig_p, out_p) for orig_p in protected_output_paths)
            ):
                expired_output_dirs.append(out_p)

    expired_prepared = [
        d for d in (PREPARED_ROOT.iterdir() if PREPARED_ROOT.is_dir() else [])
        if d.is_dir() and datetime.fromtimestamp(d.stat().st_mtime) < cutoff
    ]
    expired_uploads = [
        f for f in (WEB_UPLOADS_ROOT.rglob("*") if WEB_UPLOADS_ROOT.is_dir() else [])
        if f.is_file() and datetime.fromtimestamp(f.stat().st_mtime) < cutoff
    ]
    expired_backups = [
        d for d in (BACKUPS_ROOT.iterdir() if BACKUPS_ROOT.is_dir() else [])
        if d.is_dir() and d.name.startswith("record-retention7-") and datetime.fromtimestamp(d.stat().st_mtime) < cutoff
    ]

    pause_reason = _cleanup_pause_reason()
    summary = {
        "old_batches": len(old),
        "review_removed": len(removed),
        "review_retained": len(retained),
        "expired_output_dirs": len(expired_output_dirs),
        "expired_prepared": len(expired_prepared),
        "expired_uploads": len(expired_uploads),
        "expired_backups": len(expired_backups),
        "cleanup_paused": bool(pause_reason),
    }
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    if "--apply" not in sys.argv:
        return

    if pause_reason:
        print(json.dumps({"skipped": "cleanup_paused", "reason": pause_reason}, ensure_ascii=False), flush=True)
        return

    if not old and not removed:
        return

    backup = BACKUPS_ROOT / ("record-retention7-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
    backup.mkdir(mode=0o700, parents=True, exist_ok=True)
    if MANIFEST.is_file():
        shutil.copy2(MANIFEST, backup / "review_manifest.json")

    subprocess.run(["systemctl", "stop", "pet-image-tool"], check=True)
    try:
        if any(
            json.loads(p.read_text(encoding="utf-8")).get("status", {}).get("backend_running")
            for p in TASKS_DIR.glob("*.json")
            if not p.name.endswith(".ark_result.json")
        ):
            raise RuntimeError("New active generation detected; cleanup aborted")
        payload = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.is_file() else {"items": []}
        retained = [x for x in payload.get("items", []) if not expired(x)]
        removed = [x for x in payload.get("items", []) if expired(x)]
        ARCHIVE.mkdir(exist_ok=True)
        (backup / "task_files").mkdir(exist_ok=True)
        from pet_image_tool.service import PipelineService

        for p, r in old:
            snapshot = dict(r)
            snapshot["retention_archived_at"] = datetime.now().isoformat()
            snapshot["package_path"] = str(ARCHIVE / (p.stem + ".jsonl"))
            for f in (p, p.with_suffix(".jsonl"), p.with_suffix(".ark_result.json")):
                if f.exists():
                    shutil.copy2(f, backup / "task_files" / f.name)
                    if f.suffix == ".jsonl":
                        shutil.copy2(f, ARCHIVE / f.name)
            _atomic(ARCHIVE / p.name, snapshot)

        for p, r in old:
            for f in (p, p.with_suffix(".jsonl"), p.with_suffix(".ark_result.json")):
                if f.exists():
                    f.unlink()

        deleted_outputs = 0
        for d in expired_output_dirs:
            if d.exists():
                shutil.rmtree(d, ignore_errors=True)
                deleted_outputs += 1

        payload["items"] = retained
        payload["summary"] = PipelineService._review_summary(retained)
        if MANIFEST.is_file():
            _atomic(MANIFEST, payload)
        _atomic(
            backup / "result.json",
            {
                "cutoff": cutoff.isoformat(),
                "removed_batches": len(old),
                "removed_review_items": len(removed),
                "remaining_batches": len(records) - len(old),
                "deleted_output_dirs": deleted_outputs,
            },
        )
        print("backup", backup)
    finally:
        subprocess.run(["systemctl", "start", "pet-image-tool"], check=True)

    for d in expired_backups:
        shutil.rmtree(d, ignore_errors=True)
    for d in expired_prepared:
        shutil.rmtree(d, ignore_errors=True)
    for f in expired_uploads:
        f.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
