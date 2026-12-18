"""F02/F03. Real PostgreSQL transactions, no provider credentials or live requests."""

import csv
from concurrent.futures import ThreadPoolExecutor
from io import StringIO
from threading import Barrier
from uuid import UUID, uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import Session
from test_assignments import member
from test_library import api_key

from app.genledger import (
    GenerationBudget,
    GenerationCharge,
    accounts,
    acknowledge,
    pending,
    reconcile,
    release,
    reserve,
    settle,
)
from app.models import Account, Base, Project

pytest_plugins = ["test_library", "test_concurrent_reviews"]


def balances(db, key):
    return {row["unit"]: (row["reserved"], row["spent"], row["available"]) for row in accounts(db, key)}


def test_competing_holds_and_duplicate_receipts(postgres):
    engine = create_engine(postgres, connect_args={"options": "-c statement_timeout=15000"})
    try:
        Base.metadata.create_all(engine)
        user = uuid4()
        with Session(engine) as db, db.begin():
            db.add_all(
                [
                    Project(id="a", title="第一部"),
                    Project(id="b", title="第二部"),
                    Account(id=user, username="crew", name="制片", secret="unused"),
                ]
            )
            db.flush()
            for key, unit, cap in [("a", "USD", 900), ("b", "USD", 900), ("a", "POINTS", 20)]:
                db.add(GenerationBudget(project_id=key, unit=unit, cap=cap))

        def race(*actions):
            gate = Barrier(len(actions))
            pids = set()

            def worker(action):
                try:
                    with Session(engine) as session, session.begin():
                        pids.add(session.scalar(text("SELECT pg_backend_pid()")))
                        gate.wait(timeout=10)
                        action(session)
                    return 200
                except HTTPException as exc:
                    return exc.status_code

            with ThreadPoolExecutor(max_workers=len(actions)) as pool:
                codes = sorted(pool.map(worker, actions))
            assert len(pids) == len(actions)
            return codes

        first, second, other, points = uuid4(), uuid4(), uuid4(), uuid4()
        assert race(
            lambda db: reserve(db, "a", first, "USD", 500, user),
            lambda db: reserve(db, "a", second, "USD", 500, user),
            lambda db: reserve(db, "b", other, "USD", 500, user),
            lambda db: reserve(db, "a", points, "POINTS", 30, user),
        ) == [200, 200, 409, 409]

        with Session(engine) as db:
            assert balances(db, "a") == {"USD": (500, 0, 400), "CNY": (0, 0, 0), "POINTS": (0, 0, 20)}
            assert balances(db, "b")["USD"] == (500, 0, 400)
            winner = db.scalars(select(GenerationCharge.job_id).filter_by(project_id="a")).one()
            assert winner in {first, second}

        def receipt(db):
            assert settle(db, "a", winner, 500, "ord-1")

        assert race(receipt, receipt, receipt) == [200, 200, 200]

        def approve(db):
            reserve(db, "a", points, "POINTS", 10, user)

        assert race(approve, approve) == [200, 200]

        with Session(engine) as db:
            assert balances(db, "a") == {"USD": (0, 500, 400), "CNY": (0, 0, 0), "POINTS": (10, 0, 10)}
            assert db.scalar(select(func.count()).select_from(GenerationCharge)) == 3
            assert settle(db, "b", other, 500, "ord-1")  # External IDs need not be globally unique.
            db.rollback()
            assert balances(db, "b")["USD"] == (500, 0, 400)
            db.delete(db.get(Project, "a"))
            db.commit()
            assert db.scalar(select(func.count()).select_from(GenerationCharge)) == 1
            assert db.scalar(select(func.count()).select_from(GenerationBudget)) == 1
    finally:
        engine.dispose()


@pytest.mark.anyio
async def test_budget_permissions_and_stale_edit(production):
    admin, project, other, _ = production
    url = project + "/generation"
    route = url + "/budgets/CNY"
    body = {"limit": 300, "revision": 0, "reason": "二次试拍"}
    headers = await api_key(admin, project)
    assert (await admin.put(route, json=body, headers=headers)).status_code == 401
    for end in ("/ledger", "/ledger.csv"):
        assert (await admin.get(url + end, headers=headers)).status_code == 401
    for amount in (None, -1, True, 10**12 + 1, 1.5, "2"):
        assert (await admin.put(route, json={**body, "limit": amount})).status_code == 422
    assert (await admin.put(url + "/budgets/EUR", json=body)).status_code == 422

    async with member(admin, project, "制片") as (producer, uid):
        assert (await producer.get(other + "/generation/ledger")).status_code == 403
        assert (await producer.put(other + "/generation/budgets/CNY", json=body)).status_code == 403
        assert (await producer.get(url + "/ledger")).json()["entries"] == []
        result = (await producer.put(route, json=body)).raise_for_status().json()
        assert result == {"unit": "CNY", "limit": 300, "revision": 1, "reserved": 0, "spent": 0, "available": 300}
        assert (await producer.get(url + "/ledger.csv")).status_code == 200
        assert (await admin.put(route, json={**body, "limit": 50})).status_code == 409
        audit = (await admin.get(project + "/activity")).json()[0]
        assert audit["action"] == "调整生成预算" and audit["details"]["previous"] == 0
        for role in ("只读", "制作", "审核", None):
            (await admin.put(project + "/members/" + uid, json={"role": role})).raise_for_status()
            assert (await producer.put(route, json=body)).status_code == 403
            assert (await producer.get(url + "/ledger")).status_code == 403
            assert (await producer.get(url + "/ledger.csv")).status_code == 403


@pytest.mark.anyio
async def test_unknown_is_held_until_lookup_or_explicit_release(library, production):
    admin, project, _, _ = production
    _, db = library
    key = project.split("/")[-1]
    user = UUID((await admin.get("/api/v1/session")).json()["user"]["id"])
    url = project + "/generation"
    for unit, amount in (("USD", 100), ("POINTS", 15)):
        (await admin.put(url + "/budgets/" + unit, json={"limit": amount, "revision": 0})).raise_for_status()
    first, second, free = uuid4(), uuid4(), uuid4()
    for wrong in (None, True, 1.1, -1, 10**12 + 1):
        with pytest.raises(HTTPException, match="422"):
            reserve(db, key, free, "CNY", wrong, user)
    reserve(db, key, free, "CNY", 0, user)
    assert settle(db, key, free, 0, "zero")
    reserve(db, key, first, "USD", 80, user)
    with pytest.raises(HTTPException, match="409"):
        reserve(db, key, first, "USD", 90, user)
    pending(db, key, first, "查询超时")
    pending(db, key, first, "重试")
    db.commit()
    unresolved = (await admin.get(url + "/ledger?status=待核账")).json()
    assert unresolved["total"] == 1
    entry = unresolved["entries"][0]
    assert entry["reason"] == "查询超时" and entry["reported"] is None and entry["actual"] is None
    assert (await admin.put(url + "/budgets/USD", json={"limit": 50, "revision": 1})).status_code == 409
    assert balances(db, key)["USD"] == (80, 0, 20)
    acknowledge(db, key, first, "order-1")
    acknowledge(db, key, first, "order-1")
    db.commit()
    accepted = (await admin.get(url + "/ledger?status=已预留")).json()["entries"]
    assert len(accepted) == 1 and accepted[0]["external_id"] == "order-1" and accepted[0]["actual"] is None
    pending(db, key, first, "查单中断")
    with pytest.raises(HTTPException, match="409"):
        release(db, key, first, "已接单不可释放")
    assert settle(db, key, first, 80, "order-1")
    pending(db, key, first, "过期通知")
    with pytest.raises(HTTPException, match="409"):
        settle(db, key, first, 80, "order-2")
    reserve(db, key, second, "USD", 20, user)
    pending(db, key, second, "查询超时")
    release(db, key, second, "确认未接单")
    release(db, key, second, "重复")
    with pytest.raises(HTTPException, match="409"):
        settle(db, key, second, 20, "stale")
    reserve(db, key, second, "POINTS", 15, user)
    assert balances(db, key) == {"USD": (0, 80, 20), "CNY": (0, 0, 0), "POINTS": (15, 0, 0)}
    db.commit()
    history = (await admin.get(url + "/ledger?limit=2")).json()
    assert history["total"] == 4
    assert [e["job_id"] for e in history["entries"]] == [str(second), str(second)]
    assert [e["status"] for e in history["entries"]] == ["已预留", "已释放"]
    assert history["entries"][1]["reason"] == "确认未接单"


@pytest.mark.anyio
async def test_discrepancy_correction_keeps_original_and_exposes_overspend(library, production):
    admin, project, other, _ = production
    _, db = library
    key = project.split("/")[-1]
    user = UUID((await admin.get("/api/v1/session")).json()["user"]["id"])
    url = project + "/generation"
    job = uuid4()
    (await admin.put(url + "/budgets/USD", json={"limit": 500, "revision": 0})).raise_for_status()
    order = "=SUM(1,1)"
    reserve(db, key, job, "USD", 500, user)
    assert not settle(db, key, job, 700, order)
    assert not settle(db, key, job, 700, order)
    pending(db, key, job, "迟到通知")
    with pytest.raises(HTTPException, match="409"):
        settle(db, key, job, 500, order)
    with pytest.raises(HTTPException, match="409"):
        release(db, key, job, "误释放")
    assert balances(db, key)["USD"] == (500, 0, 0)
    with pytest.raises(HTTPException, match="422"):
        reconcile(db, key, job, 600, order, user, " ")
    for _ in range(2):
        reconcile(db, key, job, 600, order, user, "供应商对账凭证")
    assert balances(db, key)["USD"] == (0, 600, -100)
    assert settle(db, key, job, 700, order)  # A replay must not overwrite the correction.
    with pytest.raises(HTTPException, match="409"):
        reconcile(db, key, job, 701, order, user, "覆盖")
    with pytest.raises(HTTPException, match="409"):
        reserve(db, key, uuid4(), "USD", 1, user)
    reserve(db, key, uuid4(), "USD", 0, user)
    db.commit()
    result = (await admin.get(url + "/ledger?unit=USD&status=已结算")).json()
    (entry,) = result["entries"]
    assert (entry["quoted"], entry["reported"], entry["actual"]) == (500, 700, 600)
    assert entry["reviewed_by"] == entry["approved_by"] == "制片测试"
    assert entry["reason"] == "供应商对账凭证"
    assert (await admin.get(other + "/generation/ledger")).json()["total"] == 0
    response = (await admin.get(url + "/ledger.csv?unit=USD&status=已结算")).raise_for_status()
    assert "attachment" in response.headers["content-disposition"]
    content = response.content.decode("utf-8-sig")
    assert all(value not in content for value in (entry["approved_by"], entry["reason"], order))
    (record,) = csv.DictReader(StringIO(content))
    assert record["job_id"] == str(job) and record["variance"] == "100"
    assert record["reported"] == "700" and record["actual"] == "600" and record["manual"] == "1"


@pytest.mark.anyio
async def test_only_one_budget_editor_can_win_the_same_revision(room):
    crew, project, race = room
    path = project + "/generation/budgets/POINTS"
    responses = await race(
        crew["管理员"].put(path, json={"limit": 20, "revision": 0}),
        crew["制片"].put(path, json={"limit": 30, "revision": 0}),
    )
    assert sorted(r.status_code for r in responses) == [200, 409]
    saved = next(r.json() for r in responses if r.status_code == 200)
    assert saved["revision"] == 1
    totals = (await crew["制片"].get(project + "/generation/ledger")).json()["accounts"]
    assert saved == next(row for row in totals if row["unit"] == "POINTS")


@pytest.mark.anyio
async def test_confirmed_manual_payment_without_a_receipt(library, production):
    admin, project, _, _ = production
    _, db = library
    key = project.split("/")[-1]
    user = UUID((await admin.get("/api/v1/session")).json()["user"]["id"])
    url = project + "/generation"
    cap = 10**12
    (await admin.put(url + "/budgets/CNY", json={"limit": cap, "revision": 0})).raise_for_status()
    job = uuid4()
    reserve(db, key, job, "CNY", cap, user)
    pending(db, key, job, "供应商无查单接口")
    with pytest.raises(HTTPException, match="422"):
        reconcile(db, key, job, 0, "", user, "人工核账")
    reconcile(db, key, job, cap - 10, "manual_1", user, "月末账单")
    db.commit()
    snapshot = (await admin.get(url + "/ledger")).json()
    (entry,) = snapshot["entries"]
    assert entry["reported"] is None and entry["actual"] == cap - 10
    assert entry["status"] == "已结算" and entry["external_id"] == "manual_1"
    page = (await admin.get(url + "/ledger?offset=1")).json()
    assert page == {**snapshot, "entries": []}
    report = (await admin.get(url + "/ledger.csv")).raise_for_status()
    (record,) = csv.DictReader(StringIO(report.content.decode("utf-8-sig")))
    assert record["reported"] == "" and record["variance"] == "-10" and record["external_id"] == "manual_1"
    (await admin.put(project + "/archive?archived=true&revision=1")).raise_for_status()
    assert (await admin.put(url + "/budgets/CNY", json={"limit": cap - 5, "revision": 1})).status_code == 409
    assert (await admin.get(url + "/ledger")).json() == snapshot


@pytest.mark.anyio
async def test_approvers_compete_on_distinct_candidate_jobs(room, monkeypatch):
    crew, project, race = room
    admin, producer = crew["管理员"], crew["制片"]
    monkeypatch.setenv("STUDIO_GENERATOR_MODE", "local")
    monkeypatch.setenv("STUDIO_GENERATOR_DRAFT_COST", "500")
    base = project + "/generation"
    (await admin.put(base + "/budgets/USD", json={"revision": 0, "limit": 900})).raise_for_status()
    shots = (await admin.get(base)).raise_for_status().json()["shots"]
    shot = next(row for row in shots if row["inputs"] not in ("缺参考", "待复核"))
    data = {
        "shot_id": shot["id"],
        "revision": shot["revision"],
        "unit": "USD",
        "seconds": 2,
        "prompt": "站台远景",
        "request_id": str(uuid4()),
    }
    ids = (await admin.post(base + "/drafts", json=data)).raise_for_status().json()["ids"]
    jobs = (await admin.get(base)).raise_for_status().json()["jobs"]
    approvals = {row["id"]: {"jobs": [{"id": row["id"], "revision": row["revision"]}]} for row in jobs}
    results = await race(
        admin.post(base + "/approve", json=approvals[ids[0]]),
        producer.post(base + "/approve", json=approvals[ids[1]]),
    )
    assert sorted(r.status_code for r in results) == [200, 409]
    winner = ids[0] if results[0].is_success else ids[1]
    jobs = (await admin.get(base)).raise_for_status().json()["jobs"]
    assert [row["id"] for row in jobs if row["state"] == "排队中"] == [winner]
    ledger = (await admin.get(base + "/ledger")).raise_for_status().json()
    (entry,) = ledger["entries"]
    assert (entry["job_id"], entry["status"], entry["quoted"]) == (winner, "已预留", 500)
    usd = next(row for row in ledger["accounts"] if row["unit"] == "USD")
    assert usd["reserved"] == 500 and usd["available"] == 400
