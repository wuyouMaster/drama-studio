"""Shot-level production inputs. Never reconstruct an old take from today's references."""

import json
from hashlib import sha256

from sqlalchemy import update

from .access import actor
from .models import MediaVersion
from .studio import ShotData


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()


def snapshot(shot, task_id=None):
    from .inputs import _state, references

    script = {k: shot.info[k] for k in ShotData.model_fields if k in shot.info}
    photos = sorted(references(shot), key=lambda item: str(item["resource_id"]))
    plan = shot.input_plan or {}
    status = _state(plan, {})["status"]
    # A new, unfilled requirement changes what the maker was asked to use too.
    missing = sorted(
        (r["resource_id"], r["name"]) for r in plan.get("items", []) if not r.get("selected") or r.get("pending")
    )
    return {
        "status": status,
        "missing": [name for _, name in missing],
        "script": script,
        "references": photos,
        "fingerprint": digest([script, photos, status, missing]),
        "shot_revision": shot.revision,
        "task_id": str(task_id) if task_id else None,
    }


def flag_pending(db, shot, previous):
    # Writers already hold the shot lock. A later edit invalidates an earlier
    # acknowledgement, without changing accepted takes or rewriting provenance.
    if previous["fingerprint"] == snapshot(shot)["fingerprint"]:
        return
    db.execute(
        update(MediaVersion)
        .where(
            MediaVersion.shot_id == shot.id,
            MediaVersion.slot == "video",
            MediaVersion.review.in_(["待审核", "待复审", "待返工", "返工中"]),
            ~MediaVersion.input_check,
        )
        .values(input_check=True)
    )


def provenance(db, shot, prepared=None, batch_id=None, job=""):
    current = snapshot(shot)
    key = db.info.get("api_key")
    user = actor(db)
    # lock_target has already incremented the revision for an existing shot.
    current["shot_revision"] = max(1, shot.revision - 1)
    inputs = prepared or current
    return {
        **inputs,
        "actor": f"{user.name} · {user.username}",
        "actor_id": str(user.id),
        "source": "AI" if key else "网页",
        "key_id": str(key.id) if key else None,
        "batch_id": str(batch_id) if batch_id else None,
        "job": job,
        "changed": current["fingerprint"] != inputs["fingerprint"] or current["status"] in {"缺参考", "待复核"},
    }
