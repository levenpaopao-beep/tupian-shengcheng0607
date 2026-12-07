from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from threading import RLock
from typing import Mapping


REGISTRY_FILENAME = "场景权限与编号.json"
ACCOUNT_NAME_ALIASES = {"小琴": ("小王",)}
_LOCK = RLock()


def scene_owner_display_name(value: object) -> str:
    name = str(value or "").strip()
    return "小琴" if name == "小王" else name


def reserve_new_scene_access(
    scene_root: Path,
    scene_name: str,
    *,
    scope: str,
    owner_user_id: int | None = None,
    owner_username: str = "",
    assignment_source: str = "admin",
) -> tuple[str, dict]:
    """先保留唯一编号与权限，允许相同显示名称；未完成的编号也不复用。"""
    with _LOCK:
        registry = _load_registry(scene_root)
        entries = registry.get("scenes", {})
        code = max(int(registry.get("next_code", 1) or 1), _next_code_from_entries(entries))
        base_id = f"{scene_name.replace('#', '-')}（{code:04d}）"
        scene_id = base_id
        suffix = 2
        while scene_id in entries or (scene_root / scene_id).exists():
            scene_id = f"{base_id}-{suffix}"
            suffix += 1
        access = assign_scene_access(
            scene_root, scene_id, scope=scope, owner_user_id=owner_user_id,
            owner_username=owner_username, assignment_source=assignment_source,
        )
        return scene_id, access


def sync_scene_registry(
    scene_root: Path,
    scenes: list[dict],
    accounts: list[dict],
) -> dict:
    """补齐场景编号和初始权限；已有记录永远不重排、不复用编号。"""
    with _LOCK:
        registry = _load_registry(scene_root)
        changed = False
        managers = _active_managers(accounts)
        entries = registry.setdefault("scenes", {})
        next_code = max(int(registry.get("next_code", 1) or 1), _next_code_from_entries(entries))
        for scene in scenes:
            scene_id = str(scene.get("id") or scene.get("name") or "").strip()
            if not scene_id:
                continue
            matched = _manager_for_scene(scene, managers)
            if scene_id in entries:
                entry = entries[scene_id]
                if isinstance(entry, dict) and entry.get("assignment_source") not in {"admin", "owner"}:
                    expected = {
                        "scope": "exclusive" if matched else "shared",
                        "owner_user_id": int(matched["id"]) if matched else None,
                        "owner_username": str(matched["matched_name"]) if matched else "",
                        "assignment_source": "migration",
                    }
                    if any(entry.get(key) != value for key, value in expected.items()):
                        entry.update(expected)
                        changed = True
                continue
            entries[scene_id] = {
                "code": f"{next_code:04d}",
                "scope": "exclusive" if matched else "shared",
                "owner_user_id": int(matched["id"]) if matched else None,
                "owner_username": str(matched["matched_name"]) if matched else "",
                "assignment_source": "migration",
            }
            next_code += 1
            changed = True
        if int(registry.get("next_code", 1) or 1) != next_code:
            registry["next_code"] = next_code
            changed = True
        if changed:
            _write_registry(scene_root, registry)
        return registry


def assign_scene_access(
    scene_root: Path,
    scene_id: str,
    *,
    scope: str,
    owner_user_id: int | None = None,
    owner_username: str = "",
    assignment_source: str = "admin",
) -> dict:
    normalized_scope = str(scope).strip().lower()
    if normalized_scope not in {"shared", "exclusive"}:
        raise ValueError("请选择“共用场景”或指定一名店长。")
    if normalized_scope == "exclusive" and (owner_user_id is None or not owner_username.strip()):
        raise ValueError("专属场景必须指定店长。")
    normalized_source = str(assignment_source).strip().lower()
    if normalized_source not in {"admin", "owner"}:
        raise ValueError("场景归属来源无效。")
    with _LOCK:
        registry = _load_registry(scene_root)
        entries = registry.setdefault("scenes", {})
        previous = entries.get(scene_id, {})
        if previous.get("code"):
            code = str(previous["code"])
        else:
            next_code = max(int(registry.get("next_code", 1) or 1), _next_code_from_entries(entries))
            if next_code > 9999:
                raise ValueError("场景编号已超过 9999，请联系管理员处理。")
            code = f"{next_code:04d}"
            registry["next_code"] = next_code + 1
        entries[scene_id] = {
            "code": code,
            "scope": normalized_scope,
            "owner_user_id": int(owner_user_id) if normalized_scope == "exclusive" else None,
            "owner_username": owner_username.strip() if normalized_scope == "exclusive" else "",
            "assignment_source": normalized_source,
        }
        _write_registry(scene_root, registry)
        return dict(entries[scene_id])


def remove_scene_access(scene_root: Path, scene_id: str) -> None:
    """删除权限记录，但保留 next_code，确保被删编号永不复用。"""
    with _LOCK:
        registry = _load_registry(scene_root)
        if registry.setdefault("scenes", {}).pop(scene_id, None) is not None:
            _write_registry(scene_root, registry)


def decorate_visible_scenes(
    scene_root: Path,
    scenes: list[dict],
    accounts: list[dict],
    user: Mapping[str, object] | None,
) -> list[dict]:
    registry = sync_scene_registry(scene_root, scenes, accounts)
    entries = registry.get("scenes", {})
    result = []
    for scene in scenes:
        scene_id = str(scene.get("id") or scene.get("name") or "").strip()
        entry = dict(entries.get(scene_id, {}))
        if not can_view_scene(entry, user):
            continue
        item = dict(scene)
        code = str(entry.get("code", ""))
        raw_label = str(item.get("label") or item.get("name") or scene_id)
        item.update(
            {
                "scene_code": code,
                "display_label": f"{code}｜{raw_label}" if code else raw_label,
                "access_scope": str(entry.get("scope", "shared")),
                "owner_username": scene_owner_display_name(entry.get("owner_username", "")),
                "can_permanently_delete": can_permanently_delete_scene(entry, user),
            }
        )
        result.append(item)
    return result


def scene_entry(
    scene_root: Path,
    scene_id: str,
    scenes: list[dict],
    accounts: list[dict],
) -> dict:
    registry = sync_scene_registry(scene_root, scenes, accounts)
    return dict(registry.get("scenes", {}).get(scene_id, {}))


def can_view_scene(entry: Mapping[str, object], user: Mapping[str, object] | None) -> bool:
    if user is None:
        return True
    if str(user.get("role", "")) == "admin":
        return True
    scope = str(entry.get("scope", "")).strip().lower()
    if scope == "shared":
        return True
    if scope == "exclusive":
        return _same_user(entry.get("owner_user_id"), user.get("id"))
    return False


def can_permanently_delete_scene(entry: Mapping[str, object], user: Mapping[str, object] | None) -> bool:
    if user is None or str(user.get("role", "")) == "admin":
        return False
    return str(entry.get("scope", "")) == "exclusive" and _same_user(entry.get("owner_user_id"), user.get("id"))


def _active_managers(accounts: list[dict]) -> list[dict]:
    managers = []
    for account in accounts:
        username = str(account.get("username", "")).strip()
        if (
            str(account.get("role", "")) == "admin"
            or str(account.get("status", "active")) != "active"
            or not username
        ):
            continue
        for matched_name in (username, *ACCOUNT_NAME_ALIASES.get(username, ())):
            managers.append({**account, "matched_name": matched_name})
    return sorted(managers, key=lambda account: len(str(account["matched_name"])), reverse=True)


def _manager_for_scene(scene: Mapping[str, object] | str, managers: list[dict]) -> dict | None:
    if isinstance(scene, Mapping):
        candidates = [
            str(scene.get("label", "")).strip(),
            str(scene.get("id", "")).strip(),
            str(scene.get("name", "")).strip(),
        ]
    else:
        candidates = [str(scene).strip()]
    for candidate in candidates:
        if not candidate:
            continue
        matched = next(
            (manager for manager in managers if candidate.startswith(str(manager["matched_name"]))),
            None,
        )
        if matched:
            return matched
    return None


def _load_registry(scene_root: Path) -> dict:
    path = scene_root / REGISTRY_FILENAME
    if not path.exists():
        return {"version": 1, "next_code": 1, "scenes": {}}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"场景权限注册表损坏或不可读，已拒绝访问: {path}") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("scenes", {}), dict):
        raise RuntimeError(f"场景权限注册表结构无效，已拒绝访问: {path}")
    return payload


def _write_registry(scene_root: Path, registry: dict) -> None:
    scene_root.mkdir(parents=True, exist_ok=True)
    path = scene_root / REGISTRY_FILENAME
    fd, temp_name = tempfile.mkstemp(prefix=".scene_access_", suffix=".tmp", dir=scene_root)
    temp_path = Path(temp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(registry, ensure_ascii=False, indent=2))
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
    except Exception:
        temp_path.unlink(missing_ok=True)
        raise


def _next_code_from_entries(entries: Mapping[str, object]) -> int:
    values = []
    for entry in entries.values():
        if isinstance(entry, Mapping):
            try:
                values.append(int(str(entry.get("code", "0"))))
            except ValueError:
                pass
    return max(values, default=0) + 1


def _same_user(left: object, right: object) -> bool:
    try:
        return int(left) == int(right)
    except (TypeError, ValueError):
        return False
