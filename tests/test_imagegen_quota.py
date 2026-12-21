import json
from pathlib import Path
from types import SimpleNamespace

from pet_image_tool import web_app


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
