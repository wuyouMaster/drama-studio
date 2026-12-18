"""Generation charges in integer cents or whole points. Job transitions and
their charges share the caller's transaction. Only the HTTP budget editor commits.
"""

import csv
import re
from datetime import UTC, datetime
from io import StringIO
from typing import Literal, get_args
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import Field
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    func,
    select,
    text,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Mapped, aliased, mapped_column

from .access import MANAGE, Database, activity, require
from .models import Account, Base, Project
from .studio import FormData

router = APIRouter(prefix="/api/v1/projects/{key}/generation", tags=["生成费用"])
Unit = Literal["USD", "CNY", "POINTS"]
UNITS = get_args(Unit)
Status = Literal["已预留", "待核账", "已结算", "已释放"]
MAX_AMOUNT = 10**12


class GenerationBudget(Base):
    __tablename__ = "generation_budgets"
    __table_args__ = (
        CheckConstraint("unit IN ('USD','CNY','POINTS')", name="generation_unit"),
        CheckConstraint("cap BETWEEN 0 AND 1000000000000 AND revision >= 0", name="generation_cap"),
    )
    project_id: Mapped[str] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"), primary_key=True)
    unit: Mapped[str] = mapped_column(primary_key=True)
    cap: Mapped[int] = mapped_column(BigInteger, server_default="0")
    revision: Mapped[int] = mapped_column(server_default="0")


class GenerationCharge(Base):
    """One per approval. A new quote never overwrites a previous released hold."""

    __tablename__ = "generation_charges"
    __table_args__ = (
        ForeignKeyConstraint(
            ["project_id", "unit"], ["generation_budgets.project_id", "generation_budgets.unit"], ondelete="CASCADE"
        ),
        CheckConstraint(
            "quoted BETWEEN 0 AND 1000000000000 AND actual BETWEEN 0 AND 1000000000000 AND reported BETWEEN 0 AND 1000000000000",
            name="generation_amounts",
        ),
        CheckConstraint(
            "(status IN ('已预留','已释放') AND actual IS NULL AND reported IS NULL)"
            " OR (status='待核账' AND ((actual IS NULL AND reported IS NULL)"
            " OR (actual IS NOT NULL AND reported IS NOT NULL AND reported=actual AND actual<>quoted)))"
            " OR (status='已结算' AND actual IS NOT NULL)",
            name="generation_state",
        ),
        Index("generation_totals", "project_id", "unit", "status"),
        Index("generation_history", "project_id", "job_id", "id"),
        Index(
            "one_generation_charge", "project_id", "job_id", unique=True, postgresql_where=text("status <> '已释放'")
        ),
    )
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    project_id: Mapped[str]
    job_id: Mapped[UUID]
    unit: Mapped[str]
    quoted: Mapped[int] = mapped_column(BigInteger)
    reported: Mapped[int | None] = mapped_column(BigInteger)
    actual: Mapped[int | None] = mapped_column(BigInteger)
    status: Mapped[str]
    external_id: Mapped[str] = mapped_column(server_default="")
    approved_by: Mapped[UUID] = mapped_column(ForeignKey("accounts.id"))
    reviewed_by: Mapped[UUID | None] = mapped_column(ForeignKey("accounts.id"))
    reason: Mapped[str] = mapped_column(server_default="")
    created: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class BudgetEdit(FormData):
    limit: int = Field(strict=True, ge=0, le=MAX_AMOUNT)
    revision: int = Field(strict=True, ge=0)
    reason: str = Field("", max_length=500)


def _amount(value):
    if type(value) is not int or not 0 <= value <= MAX_AMOUNT:
        raise HTTPException(422, "费用须为已知的非负整数，按分或整点计")


def _latest(db, key, job_id):
    # Serialize even the first approval, where there is no row to lock and
    # competing requests could name different currencies for the same job.
    db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:scope,0))"), {"scope": f"generation-charge:{key}:{job_id}"}
    )
    return db.scalar(
        select(GenerationCharge)
        .where(GenerationCharge.project_id == key, GenerationCharge.job_id == job_id)
        .order_by(GenerationCharge.id.desc())
        .limit(1)
        .execution_options(populate_existing=True)
    )


def _lock_budget(db, key, unit):
    if unit not in UNITS:
        raise HTTPException(422, "不支持的预算单位")
    db.execute(insert(GenerationBudget).values(project_id=key, unit=unit).on_conflict_do_nothing())
    return db.get(GenerationBudget, (key, unit), with_for_update=True, populate_existing=True)


def _balances(key):
    # Reservations and spend are derived from the same rows as the statement.
    # No secondary running balance can drift after an interrupted transaction.
    totals = (
        select(
            GenerationCharge.project_id,
            GenerationCharge.unit,
            func.sum(GenerationCharge.quoted)
            .filter(GenerationCharge.status.in_(("已预留", "待核账")))
            .label("reserved"),
            func.sum(GenerationCharge.actual).filter(GenerationCharge.status == "已结算").label("spent"),
        )
        .where(GenerationCharge.project_id == key)
        .group_by(GenerationCharge.project_id, GenerationCharge.unit)
        .subquery()
    )
    return (
        select(
            GenerationBudget.unit, GenerationBudget.cap, GenerationBudget.revision, totals.c.reserved, totals.c.spent
        )
        .select_from(GenerationBudget)
        .outerjoin(
            totals, (totals.c.project_id == GenerationBudget.project_id) & (totals.c.unit == GenerationBudget.unit)
        )
        .where(GenerationBudget.project_id == key)
    )


def _accounts(rows):
    found = {r.unit: (r.cap, r.revision, int(r.reserved or 0), int(r.spent or 0)) for r in rows}
    result = []
    for unit in UNITS:
        cap, revision, held, spent = found.get(unit, (0, 0, 0, 0))
        result.append(
            {
                "unit": unit,
                "limit": cap,
                "revision": revision,
                "reserved": held,
                "spent": spent,
                "available": cap - held - spent,
            }
        )
    return result


def accounts(db, key):
    return _accounts(db.execute(_balances(key)))


def _summary(db, key, unit):
    rows = db.execute(_balances(key).where(GenerationBudget.unit == unit))
    return next(a for a in _accounts(rows) if a["unit"] == unit)


def reserve(db, key: str, job_id: UUID, unit: Unit, amount: int, by: UUID) -> None:
    """Call only after human authorization and a fresh input/quote check."""
    _amount(amount)
    old = _latest(db, key, job_id)
    if old and old.status != "已释放":
        if old.status == "已预留" and (old.unit, old.quoted, old.approved_by) == (unit, amount, by):
            return
        raise HTTPException(409, "本任务已有不同的预留或账单")
    _lock_budget(db, key, unit)
    if amount and amount > _summary(db, key, unit)["available"]:
        raise HTTPException(409, "该项目对应单位的可用预算不足")
    db.add(GenerationCharge(project_id=key, job_id=job_id, unit=unit, quoted=amount, status="已预留", approved_by=by))
    db.flush()


def pending(db, key: str, job_id: UUID, reason: str) -> None:
    """An uncertain submission retains its hold. Unknown cost is never zero."""
    row = _latest(db, key, job_id)
    if row is None:
        raise HTTPException(409, "任务没有有效的费用预留")
    if row.status != "已预留":
        return
    _lock_budget(db, key, row.unit)
    row.status = "待核账"
    row.reason = reason
    db.flush()


def release(db, key: str, job_id: UUID, reason: str) -> None:
    """Release a pending submission only after confirming the order was absent."""
    row = _latest(db, key, job_id)
    if row is None or row.status == "已释放":
        return
    if row.status == "已结算" or row.reported is not None or row.external_id:
        raise HTTPException(409, "已结算或存在账差，请先核对原单")
    _lock_budget(db, key, row.unit)
    row.status = "已释放"
    row.reason = reason
    db.flush()


def _held(db, key, job_id, external_id):
    if not external_id or not external_id.strip():
        raise HTTPException(422, "请提供外部任务号")
    row = _latest(db, key, job_id)
    if row is None or row.status == "已释放":
        raise HTTPException(409, "任务没有有效的费用预留")
    if row.external_id and row.external_id != external_id:
        raise HTTPException(409, "外部任务号与原单不一致")
    return row


def acknowledge(db, key: str, job_id: UUID, external_id: str) -> None:
    """A running receipt confirms acceptance, but it does not establish the final cost."""
    row = _held(db, key, job_id, external_id)
    if row.status == "已结算" or row.reported is not None:
        return
    if row.status == "已预留" and row.external_id:
        return
    _lock_budget(db, key, row.unit)
    row.external_id = external_id
    row.status = "已预留"
    row.reason = ""
    db.flush()


def settle(db, key: str, job_id: UUID, actual: int, external_id: str) -> bool:
    """A discrepancy keeps the original hold intact until a producer resolves it."""
    _amount(actual)
    row = _held(db, key, job_id, external_id)
    if row.status == "已结算" or row.reported is not None:
        expected = row.reported if row.reported is not None else row.actual
        if actual != expected:
            raise HTTPException(409, "回执金额与原单不一致")
        return row.status == "已结算"
    _lock_budget(db, key, row.unit)
    row.actual = row.reported = actual
    row.external_id = external_id
    row.reason = ""
    row.status = "已结算" if actual == row.quoted else "待核账"
    db.flush()
    return row.status == "已结算"


def reconcile(db, key: str, job_id: UUID, actual: int, external_id: str, by: UUID, reason: str) -> None:
    _amount(actual)
    if not reason.strip():
        raise HTTPException(422, "请填写核账依据")
    row = _held(db, key, job_id, external_id)
    if row.status == "已结算":
        if (row.actual, row.external_id, row.reviewed_by, row.reason) == (actual, external_id, by, reason):
            return
        raise HTTPException(409, "该任务已经结算")
    _lock_budget(db, key, row.unit)
    # A provider charge is historical fact. A negative available balance blocks
    # new paid work without hiding overspend or silently increasing the budget.
    row.actual = actual
    row.external_id = external_id
    row.reviewed_by = by
    row.reason = reason
    row.status = "已结算"
    db.flush()


def _project(db, key, write=False):
    require(db, key, MANAGE)
    project = db.get(Project, key, with_for_update={"read": True} if write else None)
    if not project:
        raise HTTPException(404, "项目不存在")
    if write and project.archived:
        raise HTTPException(409, "请先恢复已归档的项目")


@router.put("/budgets/{unit}")
def set_budget(key: str, unit: Unit, data: BudgetEdit, db: Database):
    _project(db, key, write=True)
    row = _lock_budget(db, key, unit)
    if row.revision != data.revision:
        raise HTTPException(409, "预算已变更，请刷新后重试")
    before = _summary(db, key, unit)
    if data.limit < before["reserved"] + before["spent"] and data.limit < row.cap:
        raise HTTPException(409, "预算不能下调至已预留及已结算金额以下")
    if row.cap != data.limit:
        activity(db, key, "调整生成预算", unit, previous=row.cap, limit=data.limit, reason=data.reason)
        row.cap = data.limit
        row.revision += 1
    result = {
        **before,
        "limit": row.cap,
        "revision": row.revision,
        "available": row.cap - before["spent"] - before["reserved"],
    }
    db.commit()
    return result


def _query(key, unit, status):
    q = select(GenerationCharge).where(GenerationCharge.project_id == key)
    if unit:
        q = q.where(GenerationCharge.unit == unit)
    if status:
        q = q.where(GenerationCharge.status == status)
    return q.order_by(GenerationCharge.id.desc())


@router.get("/ledger")
def ledger(
    key: str,
    db: Database,
    unit: Unit | None = None,
    status: Status | None = None,
    offset: int = Query(0, ge=0),
    limit: int = Query(100, ge=1, le=250),
):
    _project(db, key)
    q = _query(key, unit, status)
    approver, reviewer = aliased(Account), aliased(Account)
    # One PostgreSQL snapshot even when a receipt arrives during pagination.
    # Each charge has exactly one budget, including zero-cost work.
    line = aliased(GenerationCharge, q.limit(limit).offset(offset).subquery(), name="line")
    count = select(func.count()).select_from(q.order_by(None).subquery()).scalar_subquery()
    rows = db.execute(
        _balances(key)
        .add_columns(line, approver.name.label("approver"), reviewer.name.label("reviewer"), count.label("total"))
        .outerjoin(line, line.unit == GenerationBudget.unit)
        .outerjoin(approver, approver.id == line.approved_by)
        .outerjoin(reviewer, reviewer.id == line.reviewed_by)
        .order_by(line.id.desc())
    ).all()
    entries = []
    for row in rows:
        r = row.line
        if r is None:
            continue
        entries.append(
            {
                "id": r.id,
                "job_id": r.job_id,
                "unit": r.unit,
                "quoted": r.quoted,
                "reported": r.reported,
                "actual": r.actual,
                "status": r.status,
                "external_id": r.external_id,
                "approved_by": row.approver,
                "reviewed_by": row.reviewer,
                "reason": r.reason,
                "created": r.created,
                "updated": r.updated,
            }
        )
    return {"accounts": _accounts(rows), "entries": entries, "total": rows[0].total if rows else 0}


def _csv(rows):
    # Exclude account names, freeform notes, credentials and provider payloads.
    output = StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(
        [
            "entry",
            "job_id",
            "external_id",
            "unit",
            "units_per_major",
            "quote",
            "reported",
            "actual",
            "variance",
            "status",
            "manual",
            "created_utc",
            "updated_utc",
        ]
    )
    yield "\ufeff"
    for row in rows:
        order = row.external_id
        if order and not re.fullmatch(r"[0-9A-Za-z_][0-9A-Za-z_.:-]{0,199}", order):
            order = "[redacted]"
        writer.writerow(
            [
                row.id,
                row.job_id,
                order,
                row.unit,
                1 if row.unit == "POINTS" else 100,
                row.quoted,
                row.reported,
                row.actual,
                row.actual - row.quoted if row.actual is not None else None,
                row.status,
                int(row.reviewed_by is not None),
                row.created.astimezone(UTC).isoformat(),
                row.updated.astimezone(UTC).isoformat(),
            ]
        )
        if output.tell() >= 64 * 1024:
            yield output.getvalue()
            output.seek(0)
            output.truncate()
    if output.tell():
        yield output.getvalue()


@router.get("/ledger.csv")
def statement(key: str, db: Database, unit: Unit | None = None, status: Status | None = None):
    _project(db, key)
    rows = db.scalars(_query(key, unit, status).execution_options(yield_per=500))
    return StreamingResponse(
        _csv(rows),
        media_type="text/csv",
        headers={"Content-Disposition": 'attachment; filename="generation-ledger.csv"'},
    )
