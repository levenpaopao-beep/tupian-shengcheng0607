import json
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

from pet_image_tool import web_app
from pet_image_tool.models import AppConfig


def _write_task(task_dir: Path, task_id: str, user_id: int, username: str, hidden: bool = False):
    task_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "task_id": task_id,
        "created_at": "2026-12-21T09:00:00",
        "account_user_id": user_id,
        "account_username": username,
        "hidden_from_task_list": hidden,
    }
    (task_dir / f"{task_id}.json").write_text(json.dumps(payload), encoding="utf-8")


def test_account_imagegen_quota_50_limit(tmp_path: Path, monkeypatch):
    log_root = tmp_path / "logs" / "imagegen_tasks"
    cfg = SimpleNamespace(log_root=tmp_path / "logs", output_root=tmp_path / "outputs")
    state = SimpleNamespace(config=cfg)

    for i in range(49):
        _write_task(log_root, f"t-{i}", 101, "op_a")
    # Hidden/deleted tasks and other user's tasks must NOT count toward op_a's quota
    _write_task(log_root, "t-hidden", 101, "op_a", hidden=True)
    _write_task(log_root, "t-other", 102, "op_b", hidden=False)

    records = json.loads("[]")
    for p in sorted(log_root.glob("*.json")):
        records.append(json.loads(p.read_text(encoding="utf-8")))

    def count_for(uid: int, uname: str) -> dict:
        active = [r for r in records if not r.get("hidden_from_task_list")]
        cnt = sum(1 for r in active if r.get("account_user_id") == uid or r.get("account_username") == uname)
        return {"count": cnt, "limit": web_app.IMAGEGEN_ACCOUNT_QUOTA_LIMIT, "reached": cnt >= web_app.IMAGEGEN_ACCOUNT_QUOTA_LIMIT}

    q49 = count_for(101, "op_a")
    assert q49["count"] == 49 and q49["reached"] is False

    _write_task(log_root, "t-49", 101, "op_a")
    records = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(log_root.glob("*.json"))]
    q50 = count_for(101, "op_a")
    assert q50["count"] == 50 and q50["reached"] is True

    # Delete 1 task -> drops back to 49
    web_app._delete_imagegen_task_record(state, "t-0")
    records = [json.loads(p.read_text(encoding="utf-8")) for p in sorted(log_root.glob("*.json"))]
    q_after = count_for(101, "op_a")
    assert q_after["count"] == 49 and q_after["reached"] is False


def _write_full_task(
    task_dir: Path,
    task_id: str,
    user_id: int,
    username: str,
    *,
    created_at: str,
    hidden: bool = False,
):
    task_dir.mkdir(parents=True, exist_ok=True)
    package_path = task_dir / f"{task_id}.jsonl"
    package_path.write_text("", encoding="utf-8")
    payload = {
        "task_id": task_id,
        "created_at": created_at,
        "package_path": str(package_path),
        "engine": "ark",
        "account_user_id": user_id,
        "account_username": username,
        "hidden_from_task_list": hidden,
    }
    (task_dir / f"{task_id}.json").write_text(json.dumps(payload), encoding="utf-8")


def test_account_imagegen_quota_counts_today_tasks(tmp_path: Path):
    cfg = AppConfig(
        general_rules_path=tmp_path / "rules1.md",
        pipeline_rules_path=tmp_path / "rules2.md",
        product_data_path=tmp_path / "products.csv",
        model_library_path=tmp_path / "models",
        scene_library_path=tmp_path / "scenes",
        output_root=tmp_path / "outputs",
        log_root=tmp_path / "logs",
        workflow_template_path=tmp_path / "workflow.json",
    )
    for d in (cfg.model_library_path, cfg.scene_library_path, cfg.output_root, cfg.log_root):
        d.mkdir(parents=True, exist_ok=True)

    task_dir = cfg.log_root / "imagegen_tasks"
    for i in range(49):
        _write_full_task(
            task_dir,
            f"20261220-090000-{i:02d}",
            101,
            "op_a",
            created_at="2026-12-20T09:00:00",
        )
    # Hidden/deleted tasks and other user's tasks must NOT count toward op_a's quota
    _write_full_task(
        task_dir,
        "20261220-090000-hidden",
        101,
        "op_a",
        created_at="2026-12-20T09:00:00",
        hidden=True,
    )
    _write_full_task(
        task_dir,
        "20261220-090000-other",
        102,
        "op_b",
        created_at="2026-12-20T09:00:00",
    )

    state = web_app.WebAppState(config=cfg)
    handler_cls = web_app._make_handler(state)
    handler = handler_cls.__new__(handler_cls)
    handler.headers = {"X-Pet-Account-Mode": "1"}
    user = {"id": 101, "username": "op_a"}

    q49 = handler._account_imagegen_quota(user)
    assert q49["count"] == 49 and q49["reached"] is False

    today_prefix = datetime.now().strftime("%Y%m%d")
    today_task_id = f"{today_prefix}-090000-today"
    _write_full_task(
        task_dir,
        today_task_id,
        101,
        "op_a",
        created_at=datetime.now().isoformat(timespec="seconds"),
    )

    q50 = handler._account_imagegen_quota(user)
    assert q50["count"] == 50 and q50["reached"] is True

    web_app._delete_imagegen_task_record(state, today_task_id)
    q_after = handler._account_imagegen_quota(user)
    assert q_after["count"] == 49 and q_after["reached"] is False
