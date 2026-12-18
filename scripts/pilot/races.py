"""D01 regression run via load.py race. Never accepts an external URL."""

import asyncio
from collections import Counter
from time import monotonic

from load import MOVIE, PROJECT, card, decision, log, metrics, note
from sqlalchemy import text


async def exercise(clients, rows, engine):
    with engine.connect() as conn:
        owner = str(conn.scalar(text("select id from accounts where username='local-12'")))
        versions = {(a, n): v for a, n, v in conn.execute(text("select shot_id,number,id from media_versions"))}
    media = MOVIE.read_bytes()
    key = await clients[12].post(PROJECT + "/api-keys", json={"scope": "deliver", "name": "D01"})
    auth = {"Authorization": "Bearer " + key.raise_for_status().json()["secret"]}
    results = Counter()
    times = []
    comments = {}
    expected_active = {}
    expected_edits = {}
    expected_decisions = {}
    replacements = set()
    start = monotonic()

    async def raced(*requests):
        before = monotonic()
        res = await asyncio.gather(*requests)
        times.append((monotonic() - before) * 1000)
        results.update(r.status_code for r in res)
        for r in res:
            if r.status_code not in (200, 201, 409):
                raise AssertionError((r.status_code, r.text[:160]))
        return res

    def winner(pair):
        assert sorted(r.status_code for r in pair) == [200, 409], [(r.status_code, r.text[:140]) for r in pair]
        return 0 if pair[0].is_success else 1

    for k in range(100):
        # Keep 20 sessions in flight. A read-only user opens a brief while
        # 19 authors annotate different shots; retry all requests concurrently.
        distinct = rows[500 + (k % 25) * 20 : 520 + (k % 25) * 20]
        payloads = [note() for _ in range(19)]
        for i, body in enumerate(payloads):
            comments[body["request_id"]] = str(distinct[i][1])

        def annotate(distinct=distinct, payloads=payloads):
            return [c.post(decision(distinct[i]), json=body) for i, (c, body) in enumerate(zip(clients, payloads))]

        def brief(distinct=distinct):
            return clients[19].get(f"{PROJECT}/shots/{distinct[-1][0]}/brief")

        initial = await raced(*annotate(), brief())
        assert all(r.is_success for r in initial)
        # Race two different decisions on one cut, two edits to one script
        # and two approved working selections. Other shots are independent.
        sid = rows[100 + k][0]
        selection = rows[400 + k][0]
        target = f"episodes/one/shots/{sid}?revision=1&shot_revision=1"
        reject = {"action": "退回返工", "message": "调色复核", "owner_id": owner}
        choices = [versions[selection, j] for j in [1, 3]]
        switch = f"episodes/one/shots/{selection}/versions/"
        wave = await raced(
            clients[0].post(decision(rows[k]), json={"action": "通过并采用"}),
            clients[1].post(decision(rows[k]), json=reject),
            *(clients[j + 2].put(target, json=card(100 + k, "调整" + str(j))) for j in range(2)),
            *(
                clients[j + 4].put(switch + str(v) + "?active=true&revision=1&shot_revision=1")
                for j, v in enumerate(choices)
            ),
            clients[6].post(decision(rows[200 + k]), json=reject),
            *annotate(),
            brief(),
        )
        approval = winner(wave[:2])
        expected_decisions[rows[k][1]] = "退回返工" if approval else "通过并采用"
        expected_active[rows[k][0]] = versions[rows[k][0], 4 if approval else 5]
        expected_edits[sid] = "调整" + str(winner(wave[2:4]))
        expected_active[selection] = choices[winner(wave[4:6])]
        assert wave[6].is_success and wave[-1].is_success
        for first, replay in zip(initial, wave[7:-1]):
            assert (
                replay.is_success
                and replay.json()["replayed"]
                and first.json()["event_id"] == replay.json()["event_id"]
            )

        def delivery(index, replace, client, k=k):
            shot, old = rows[index + k]
            url = f"ai/shots/{shot}/deliveries?revision=1&shot_revision=" + (
                "2&replaces=" + str(old) if replace else "1"
            )
            return clients[client].post(
                url,
                headers={**auth, "Idempotency-Key": f"shot-{index + k}"},
                files={"video": ("frame.mp4", media, "video/mp4")},
                data={"note": "修订门框色温"},
            )

        repeat = await raced(
            delivery(200, True, 12), delivery(200, True, 13), delivery(300, False, 12), delivery(300, False, 13)
        )
        for a, b in ((repeat[0], repeat[1]), (repeat[2], repeat[3])):
            assert a.is_success and b.is_success and a.json() == b.json(), (a.status_code, b.status_code, a.text[:180])
            assert len(a.json()["versions"]) == 1
        replacements.add((rows[200 + k][1], repeat[0].json()["versions"][0]["id"]))
        if (k + 1) % 20 == 0:
            log(rounds=k + 1, http=results, wave_ms=metrics(times))
    with engine.connect() as conn:

        def scalar(sql):
            return conn.scalar(text(sql))

        saved = dict(
            conn.execute(
                text("select request_id::text,version_id::text from review_events where request_id is not null")
            ).all()
        )
        assert len(comments) == 1900 and saved == comments
        assert scalar("select count(*) from review_events where action='意见'") == 11900
        assert scalar("select count(*) from media_versions") == 5200
        assert scalar("select count(*) from api_receipts") == 200
        assert scalar("select count(*) from media_versions where active") == 1000
        active = dict(conn.execute(text("select shot_id,id from media_versions where active")).all())
        assert len(active) == 1000 and expected_active.items() <= active.items()
        decisions = dict(
            conn.execute(
                text("select version_id,action from review_events where action in ('通过并采用','退回返工')")
            ).all()
        )
        assert expected_decisions.items() <= decisions.items() and len(decisions) == 200
        assert scalar("select count(*) from review_events where action in ('通过并采用','退回返工')") == 200
        assert expected_edits.items() <= dict(conn.execute(text("select id,info->>'动作' from shots")).all()).items()
        assert (
            set(
                conn.execute(
                    text("select replaces,id::text from media_versions where replaces is not null and review='待复审'")
                ).all()
            )
            == replacements
        )
        assert (
            scalar(
                "select count(*) from tasks t join media_versions m on t.version_id=m.id where m.replaces is not null and t.owner_id is not null"
            )
            == 100
        )
        # Approve-and-select and direct switches both create adoption history.
        audit = conn.execute(
            text("select target,details->>'version' from production_events where action='工作采用'")
        ).all()
        won = {str(s): str(v) for s, v in expected_active.items() if v != versions[s, 4]}
        assert len(audit) == len(won) and dict(audit) == won
        assert results[409] == 300
        log(
            verified=True,
            seconds=round(monotonic() - start, 2),
            requests=sum(results.values()),
            http=results,
            distinct_comments=len(saved),
            unique_receipts=200,
            replacements=len(replacements),
            active=len(active),
            decisions=Counter(expected_decisions.values()),
            wrong_edits=0,
        )
