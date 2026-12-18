"""Executor contract tests. All requests stay on the loopback interface."""

import os
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from secrets import token_urlsafe
from uuid import uuid4

import av
import pytest
from PIL import Image, ImageChops, ImageStat

from app import generator as g

pytestmark = pytest.mark.usefixtures("synthetic")


@pytest.fixture
def synthetic(monkeypatch):
    for name in tuple(os.environ):
        if name.startswith("STUDIO_GENERATOR_"):
            monkeypatch.delenv(name)


@pytest.fixture
def spec():
    return {
        "id": str(uuid4()),
        "shot_code": "SC01-02",
        "stage": "draft",
        "seed": 303,
        "seconds": 2,
        "prompt": "暮色中的灯塔，缓慢推进",
        "dialogue": "灯亮了",
        "unit": "CNY",
        "parent_id": None,
        "parent_external_id": None,
        "fingerprint": sha256(b"pilot").hexdigest(),
        "quote": None,
    }


@pytest.fixture
def site(monkeypatch, synthetic):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts" / "pilot"))
    from generator_mock import server

    with server(token_urlsafe()) as pilot:
        monkeypatch.setenv("STUDIO_GENERATOR_MODE", "http")
        monkeypatch.setenv("STUDIO_GENERATOR_URL", pilot.url)
        monkeypatch.setenv("STUDIO_GENERATOR_PAID", "1")
        monkeypatch.setenv("STUDIO_GENERATOR_KEY", pilot.key)
        yield pilot


def reference():
    buf = BytesIO()
    Image.linear_gradient("L").convert("RGB").save(buf, "PNG")
    return {"reference-0.png": buf.getvalue()}


def decode(path, size=(640, 360)):
    with av.open(str(path)) as movie:
        assert movie.streams.video[0].cctx.name == "h264"
        assert movie.duration == 2 * av.time_base
        frames = list(movie.decode(video=0))
        assert len(frames) == 48 and frames[0].time == 0
        first, last = frames[0].to_image(), frames[-1].to_image()
        assert first.size == last.size == size
        assert ImageChops.difference(first, last).getbbox()
        return first


def test_drafts_and_refinement(spec, tmp_path):
    assert g.describe()["enabled"] and g.describe()["mode"] == "local"
    assert g.quote(spec) == 0
    drafts = []
    for i in range(3):
        draft = tmp_path / f"draft-{i}.mp4"
        g.render(dict(spec, seed=spec["seed"] + i), {}, draft)
        drafts.append(decode(draft))
    assert len({image.tobytes() for image in drafts}) == 3
    chosen = (tmp_path / "draft-0.mp4").read_bytes()
    dest = tmp_path / "final.mp4"
    g.render(dict(spec, id=str(uuid4()), parent_id=spec["id"], stage="final"), {"parent.mp4": chosen}, dest)
    first = decode(dest, (1280, 720))
    delta = ImageStat.Stat(ImageChops.difference(first.resize(drafts[0].size), drafts[0]))
    assert max(delta.mean) < 8


def test_reference_image_and_bad_media(spec, tmp_path):
    dest = tmp_path / "take.mp4"
    g.render(spec, reference(), dest)
    first = decode(dest)
    assert first.getpixel((320, 320))[0] - first.getpixel((320, 40))[0] > 80
    good = dest.read_bytes()
    for seconds, files in [(1, {}), (11, {}), (2, {"reference-0.jpg": b"broken"})]:
        with pytest.raises(g.GeneratorError, match=g.NO_RENDER):
            g.render(dict(spec, seconds=seconds), files, dest)
    assert dest.read_bytes() == good


def test_minor_units(spec, monkeypatch):
    monkeypatch.setenv("STUDIO_GENERATOR_FINAL_COST", "1500")
    assert g.quote(dict(spec, stage="final")) == 1500
    assert g.quote(spec) == 0
    for invalid in ("", "-3", "1.1", "1000000000001"):
        monkeypatch.setenv("STUDIO_GENERATOR_DRAFT_COST", invalid)
        assert g.quote(spec) is None


def test_http_config_and_opt_in(site, spec, monkeypatch):
    with pytest.raises(g.GeneratorError, match=g.UNAVAILABLE):
        g.submit(spec, {}, "")
    spec["quote"] = 500
    desc = g.describe()
    assert desc["enabled"] and desc["lookup"] and site.key not in str(desc) and site.url not in str(desc)
    monkeypatch.setenv("STUDIO_GENERATOR_KEY", token_urlsafe())
    assert g.describe()["identity"] == desc["identity"] and g.quote(spec) is None
    monkeypatch.setenv("STUDIO_GENERATOR_KEY", site.key)
    for name, value in (
        ("PAID", "0"),
        ("KEY", ""),
        ("URL", "http://service.invalid"),
        ("URL", "https://user:password@service.invalid/"),
        ("URL", site.url + "?key=bad"),
        ("CALLBACK_BASE", "http://service.invalid"),
    ):
        with monkeypatch.context() as section:
            section.setenv("STUDIO_GENERATOR_" + name, value)
            assert not g.describe()["enabled"] and g.quote(spec) is None
            with pytest.raises(g.GeneratorError, match=g.UNAVAILABLE):
                g.submit(spec, {}, "")
    assert site.posts == 0 and site.quotes == []


def test_executor_does_not_follow_redirects(site, spec, monkeypatch):
    seen = []
    client = g.httpx.Client

    def redirect(request):
        seen.append(request.url.path)
        return g.httpx.Response(307, headers={"Location": "https://service.invalid/elsewhere"})

    monkeypatch.setattr(g.httpx, "Client", lambda **kw: client(transport=g.httpx.MockTransport(redirect), **kw))
    with pytest.raises(g.GeneratorError, match=g.AMBIGUOUS):
        g.submit(dict(spec, quote=500), reference(), "")
    assert seen == ["/jobs"]


def test_ambiguous_submit_lookup_and_download(site, spec, tmp_path, monkeypatch):
    site.scenario = "lost"
    callback = "http://127.0.0.1:8123"
    monkeypatch.setenv("STUDIO_GENERATOR_CALLBACK_BASE", callback)
    token = token_urlsafe()
    spec["quote"] = g.quote(spec)
    assert spec["quote"] == 500
    assert site.quotes == [{"id": spec["id"], "stage": "draft", "seconds": 2, "unit": "CNY"}]
    with pytest.raises(g.GeneratorError, match=g.AMBIGUOUS):
        g.submit(spec, reference(), token)
    job = site.jobs[spec["id"]]
    assert job["spec"] == spec
    assert job["callback"] == {
        "callback_url": f"{callback}/api/v1/execution/{spec['id']}/events",
        "callback_token": token,
    }
    receipt = g.lookup(spec)
    assert receipt == job["receipt"] and receipt["actual"] == 500
    dest = tmp_path / "out.mp4"
    g.download(spec, receipt["external_id"], dest)
    assert sha256(dest.read_bytes()).hexdigest() == receipt["sha256"]
    decode(dest)
    assert site.posts == 1 and site.reads == 2

    monkeypatch.setenv("STUDIO_GENERATOR_LOOKUP", "0")
    with pytest.raises(g.GeneratorError, match=g.NO_LOOKUP):
        g.lookup(spec)
    assert site.reads == 2 and site.posts == 1
    monkeypatch.setattr(g, "MAX_VIDEO", 2)
    dest.write_bytes(b"prior")
    with pytest.raises(g.GeneratorError, match=g.NO_FILE):
        g.download(spec, receipt["external_id"], dest)
    assert dest.read_bytes() == b"prior"


def test_idempotent_executor_and_parent_input(site, spec, tmp_path):
    spec["quote"] = g.quote(spec)
    receipt = g.submit(spec, {}, token_urlsafe())
    job = site.jobs[spec["id"]]
    assert job["callback"] == {}
    assert receipt == g.submit(spec, {}, token_urlsafe())
    with pytest.raises(g.GeneratorError, match=g.AMBIGUOUS):
        g.submit(dict(spec, prompt="different"), {}, "")
    assert len(site.jobs) == 1 and job["receipt"] == receipt
    final = dict(spec, stage="final", id=str(uuid4()), parent_id=spec["id"], parent_external_id=receipt["external_id"])
    final["quote"] = g.quote(final)
    result = g.submit(final, {"parent.mp4": job["data"]}, "")
    assert result["actual"] == 1500 and len(site.jobs) == 2
    assert site.jobs[final["id"]]["fingerprint"][1]["parent.mp4"] == receipt["sha256"]
    dest = tmp_path / "take.mp4"
    g.download(final, result["external_id"], dest)
    decode(dest, (1280, 720))


def test_unknown_quote_failed_job_and_untrusted_receipt(site, spec):
    for value in (None, True, "12", -1, 10**12 + 1):
        site.draft = value
        assert g.quote(spec) is None
    site.draft = 200
    spec["quote"] = g.quote(spec)
    site.draft = 201
    failed = g.submit(spec, {}, "")
    assert failed["status"] == "failed" and failed["actual"] == 0
    job = site.jobs[spec["id"]]
    for invalid in (
        {"external_id": "../other"},
        {"unit": "USD"},
        {"request_id": str(uuid4())},
        {"seq": False},
        {"seq": 0},
        {"status": "OK"},
        {"actual": True},
        {"actual": None},
        {"actual": -1},
        {"actual": 10**12 + 1},
        {"sha256": "not a digest"},
        {"unexpected_data": "x" * 17000},
    ):
        job["receipt"] = {**failed, **invalid}
        with pytest.raises(g.GeneratorError, match=g.AMBIGUOUS):
            g.lookup(spec)
    job["receipt"] = {**failed, "url": "https://service.invalid", "detail": site.key}
    assert g.lookup(spec) == failed
