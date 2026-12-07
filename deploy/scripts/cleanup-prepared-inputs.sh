#!/usr/bin/env bash
set -euo pipefail

pet_image_tool_root="${PET_IMAGE_TOOL_ROOT:-/opt/pet-image-tool}"
prepared_dir="${PET_IMAGE_TOOL_PREPARED_INPUT_DIR:-$pet_image_tool_root/web_prepared_inputs}"
retention_days="${PET_IMAGE_TOOL_PREPARED_INPUT_RETENTION_DAYS:-7}"
dry_run="${PET_IMAGE_TOOL_PREPARED_INPUT_DRY_RUN:-0}"

if [[ ! "$retention_days" =~ ^[0-9]+$ ]]; then
  echo "PET_IMAGE_TOOL_PREPARED_INPUT_RETENTION_DAYS 必须是非负整数。" >&2
  exit 1
fi

if [[ ! -d "$prepared_dir" ]]; then
  echo "中间素材目录不存在，跳过：$prepared_dir"
  exit 0
fi

python3 - "$prepared_dir" "$retention_days" "$dry_run" <<'PY'
import os
import re
import shutil
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

prepared_dir = Path(sys.argv[1])
retention_days = int(sys.argv[2])
dry_run = sys.argv[3] == "1"

cutoff = datetime.now() - timedelta(days=retention_days)
task_name_pattern = re.compile(r"^(\d{8})-(\d{6})-")


def task_created_at(path: Path) -> datetime:
    match = task_name_pattern.match(path.name)
    if match:
        stamp = "".join(match.groups())
        try:
            return datetime.strptime(stamp, "%Y%m%d%H%M%S")
        except ValueError:
            pass
    return datetime.fromtimestamp(path.stat().st_mtime)


def dir_bytes(path: Path) -> int:
    total = 0
    for child in path.rglob("*"):
        if child.is_file():
            try:
                total += child.stat().st_size
            except FileNotFoundError:
                continue
    return total


def human_size(size: int) -> str:
    units = ["B", "KB", "MB", "GB", "TB"]
    value = float(size)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{value:.1f}{unit}"
        value /= 1024
    return f"{size}B"


candidates = []
for child in sorted(prepared_dir.iterdir()):
    if not child.is_dir():
        continue
    created_at = task_created_at(child)
    if created_at <= cutoff:
        size = dir_bytes(child)
        candidates.append((child, created_at, size))

print(f"prepared_dir={prepared_dir}")
print(f"retention_days={retention_days}")
print(f"dry_run={int(dry_run)}")
print(f"cutoff={cutoff.strftime('%Y-%m-%d %H:%M:%S')}")
print(f"expired_dirs={len(candidates)}")

total_bytes = sum(size for _, _, size in candidates)
print(f"expired_total={human_size(total_bytes)}")

for path, created_at, size in candidates[:20]:
    print(
        f"candidate={path.name}\tcreated_at={created_at.strftime('%Y-%m-%d %H:%M:%S')}\tsize={human_size(size)}"
    )

if len(candidates) > 20:
    print(f"candidate_more={len(candidates) - 20}")

if dry_run:
    print("dry_run=1，未删除任何目录。")
    sys.exit(0)

deleted = 0
deleted_bytes = 0
for path, _, size in candidates:
    shutil.rmtree(path, ignore_errors=False)
    deleted += 1
    deleted_bytes += size

print(f"deleted_dirs={deleted}")
print(f"deleted_total={human_size(deleted_bytes)}")
PY
