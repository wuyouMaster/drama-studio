"""A single deployment-selected video executor. No endpoint or credential comes from a job."""

import json
import os
import re
from dataclasses import dataclass, field
from hashlib import sha256
from ipaddress import ip_address
from math import pi, sin
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
from uuid import UUID

import av
import httpx
from PIL import Image, ImageDraw, ImageOps

MAX_COST = 10**12
MAX_VIDEO = 1024**3
TRANSPORT_ERRORS = (httpx.HTTPError, httpx.InvalidURL, ValueError, KeyError, TypeError, RecursionError, OSError)
UNAVAILABLE = "执行器未启用或配置不完整"
AMBIGUOUS = "执行器回执无法确认，请查原单"
NO_LOOKUP = "执行器不支持查单"
NO_FILE = "生成结果下载失败，请重试取回"
NO_RENDER = "本地预演失败，请核对输入"
JOB_ID = re.compile(r"[A-Za-z0-9_.:-]{1,128}")
MIMES = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp", "png": "image/png", "mp4": "video/mp4"}


class GeneratorError(RuntimeError):
    """A public, sanitized failure. An ambiguous POST must never trigger another POST."""


def _base(value):
    if not value or any(c.isspace() or c in "\\?#" for c in value):
        return ""
    try:
        url = httpx.URL(value)
        if not url.host or url.userinfo or url.query or url.fragment:
            return ""
        if url.scheme == "http":
            if url.host != "localhost" and not ip_address(url.host).is_loopback:
                return ""
        elif url.scheme != "https":
            return ""
        return str(url).rstrip("/")
    except (ValueError, httpx.InvalidURL):
        return ""


@dataclass(frozen=True)
class _Config:
    mode: str
    url: str
    callback: str | None
    key: str = field(repr=False)
    paid: bool
    lookup: bool

    @property
    def enabled(self):
        return self.mode == "local" or bool(
            self.mode == "http"
            and self.paid
            and self.key
            and self.key.isascii()
            and self.key.isprintable()
            and " " not in self.key
            and self.url
            and self.callback != ""
        )


def _config():
    env = os.environ
    mode = env.get("STUDIO_GENERATOR_MODE", "local").strip().lower()
    callback = env.get("STUDIO_GENERATOR_CALLBACK_BASE")
    return _Config(
        mode=mode,
        url=_base(env.get("STUDIO_GENERATOR_URL")),
        callback=_base(callback) if callback else None,
        key=env.get("STUDIO_GENERATOR_KEY", "").strip(),
        paid=env.get("STUDIO_GENERATOR_PAID") == "1",
        lookup=mode == "http" and env.get("STUDIO_GENERATOR_LOOKUP", "1") == "1",
    )


def describe():
    cfg = _config()
    local = cfg.mode == "local"
    # Hold the destination stable across quote, approval and execution while allowing key rotation.
    identity = "local-v1" if local else f"{cfg.mode}|{cfg.url}|{cfg.callback}"
    return {
        "mode": cfg.mode,
        "name": "本地预演" if local else "HTTP 执行器",
        "enabled": cfg.enabled,
        "lookup": cfg.lookup,
        "identity": sha256(identity.encode()).hexdigest(),
    }


def _client(cfg):
    if cfg.mode != "http" or not cfg.enabled:
        raise GeneratorError(UNAVAILABLE)
    return httpx.Client(
        headers={"Authorization": f"Bearer {cfg.key}", "Accept-Encoding": "identity"},
        follow_redirects=False,
        timeout=httpx.Timeout(30, connect=5),
        trust_env=False,
    )


def _chunks(response, limit):
    response.raise_for_status()
    if response.headers.get("content-encoding", "identity").lower() != "identity":
        raise ValueError
    length = int(response.headers["content-length"]) if "content-length" in response.headers else None
    if length is not None and not 0 < length <= limit:
        raise ValueError
    size = 0
    for chunk in response.iter_raw(chunk_size=min(256 * 1024, limit)):
        size += len(chunk)
        if size > limit:
            raise ValueError
        yield chunk
    if size == 0 or (length is not None and length != size):
        raise ValueError


def _request(cfg, method, path, **kwargs):
    with _client(cfg) as client, client.stream(method, cfg.url + path, **kwargs) as response:
        data = json.loads(b"".join(_chunks(response, 16 * 1024)))
    if not isinstance(data, dict):
        raise TypeError
    return data


def _amount(n):
    return n if type(n) is int and 0 <= n <= MAX_COST else None


def quote(spec: dict) -> int | None:
    """One job, denominated in integer minor units. Never send a prompt for a price check."""
    cfg = _config()
    if not cfg.enabled:
        return None
    try:
        stage = spec["stage"]
        if stage not in ("draft", "final"):
            return None
        if cfg.mode == "local":
            value = os.getenv(f"STUDIO_GENERATOR_{stage.upper()}_COST", "0")
            return _amount(int(value)) if re.fullmatch(r"[0-9]{1,13}", value) else None
        request = {key: spec[key] for key in ("id", "stage", "seconds", "unit")}
        result = _request(cfg, "POST", "/quotes", json=request)
        if result.get("unit") == spec["unit"]:
            return _amount(result.get("quote"))
    except TRANSPORT_ERRORS:
        pass
    return None


def _receipt(data, spec=None):
    """Return only recognized receipt fields. Never persist provider text or media URLs."""
    status = data.get("status")
    ext = data.get("external_id")
    seq = data.get("seq")
    if (
        not isinstance(ext, str)
        or not JOB_ID.fullmatch(ext)
        or type(seq) is not int
        or not 1 <= seq <= 2147483647
        or status not in ("running", "succeeded", "failed")
        or (spec is not None and data.get("unit", spec["unit"]) != spec["unit"])
        or (spec is not None and data.get("request_id", spec["id"]) != spec["id"])
    ):
        raise ValueError
    receipt = {"external_id": ext, "seq": seq, "status": status}
    if status != "running":
        cost = _amount(data.get("actual"))
        if cost is None:
            raise ValueError
        receipt["actual"] = cost
    if data.get("sha256") is not None:
        checksum = data["sha256"]
        if not isinstance(checksum, str) or not re.fullmatch(r"[0-9a-f]{64}", checksum):
            raise ValueError
        receipt["sha256"] = checksum
    return receipt


def submit(spec: dict, files: dict[str, bytes], token: str) -> dict:
    """One POST. Any transport, status or schema failure leaves acceptance unknown."""
    cfg = _config()
    if _amount(spec.get("quote")) is None or spec.get("unit") not in ("USD", "CNY", "POINTS"):
        raise GeneratorError(UNAVAILABLE)
    try:
        uid = str(UUID(str(spec["id"])))
        fields = {"spec": (None, json.dumps(spec, ensure_ascii=False, default=str), "application/json")}
        if cfg.callback:
            if not token:
                raise GeneratorError(UNAVAILABLE)
            fields["callback_url"] = (None, f"{cfg.callback}/api/v1/execution/{uid}/events")
            fields["callback_token"] = (None, token)
        for name, blob in files.items():
            if not re.fullmatch(r"reference-\d+\.(jpg|jpeg|png|webp)|parent\.mp4", name):
                raise ValueError
            fields[name] = (name, blob, MIMES[name.rsplit(".", 1)[1]])
        result = _request(cfg, "POST", "/jobs", files=fields, headers={"Idempotency-Key": uid})
        return _receipt(result, spec)
    except TRANSPORT_ERRORS:
        raise GeneratorError(AMBIGUOUS) from None


def lookup(spec: dict) -> dict:
    cfg = _config()
    if not cfg.lookup:
        raise GeneratorError(NO_LOOKUP)
    try:
        uid = str(UUID(str(spec["id"])))
        result = _request(cfg, "GET", "/jobs/" + uid)
        return _receipt(result, spec)
    except TRANSPORT_ERRORS:
        raise GeneratorError(AMBIGUOUS) from None


def download(spec: dict, external_id: str, dest: Path) -> None:
    """A fixed origin and path prevent an executor receipt from directing outbound requests."""
    cfg = _config()
    try:
        uid = str(UUID(str(spec["id"])))
        if not JOB_ID.fullmatch(external_id):
            raise ValueError
        with TemporaryDirectory(dir=dest.parent) as tmp, _client(cfg) as client:
            file = Path(tmp) / "result.mp4"
            with (
                client.stream("GET", cfg.url + f"/jobs/{uid}/file", params={"external_id": external_id}) as response,
                file.open("wb") as out,
            ):
                for chunk in _chunks(response, MAX_VIDEO):
                    out.write(chunk)
            file.replace(dest)
    except TRANSPORT_ERRORS:
        raise GeneratorError(NO_FILE) from None


# Free animatic. The reference drive and the procedural harbor use the same
# seeded framing at both resolutions, independent of the business request ID.
def _harbor(rng):
    w, h = 1600, 900
    background = Image.new("RGB", (w, h))
    draw = ImageDraw.Draw(background, "RGBA")
    top, haze, sea = rng.choice(
        [
            ((23, 45, 80), (253, 152, 100), (17, 33, 55)),
            ((18, 41, 58), (130, 205, 194), (12, 41, 48)),
            ((44, 38, 81), (255, 184, 147), (35, 39, 67)),
        ]
    )
    coast = 561
    x, y = rng.choice((468, 1097)), rng.randint(280, 365)
    for line in range(h):
        base, edge = (top, haze) if line < coast else (haze, sea)
        f = line / coast if line < coast else ((line - coast) / (h - coast)) ** 0.46
        draw.line((0, line, w, line), tuple(round(a + (b - a) * f) for a, b in zip(base, edge, strict=True)))
    for _ in range(190):
        a, b = rng.randrange(w), rng.randrange(235)
        draw.ellipse((a, b, a + 2, b + 2), (242, 247, 255, rng.randint(40, 160)))
    light = (255, 226, 163)
    for r in range(280, 79, -6):
        draw.ellipse((x - r, y - r, x + r, y + r), (*light, 3))
    draw.ellipse((x - 74, y - 74, x + 74, y + 74), fill=(255, 239, 196))
    for _ in range(48):
        a, b = rng.randrange(w), rng.randint(207, 428)
        draw.ellipse((a - 150, b, a + 180, b + rng.randint(4, 19)), (*haze, rng.randint(12, 72)))
    for level in range(4):
        ridge = []
        for a in range(-40, w + 50, 25):
            altitude = 124 + 64 * sin(a / 202 + level) + 30 * sin(a / 71 + level) + rng.uniform(-23, 23)
            ridge.append((a, coast - altitude * (1 - level / 5)))
        draw.polygon([(0, coast), *ridge, (w, coast)], (*sea, 74 + level * 25))
    for _ in range(108):
        a = rng.randrange(w)
        b = rng.randint(514, 558)
        width = rng.randint(9, 41)
        draw.rectangle((a, b, a + width, coast), fill=(*sea, 192))
        draw.polygon([(a - 4, b), (a + width // 2, b - 9), (a + width + 4, b)], fill=sea)
        for i in range(a + 3, a + width - 2, 8):
            if rng.random() < 0.62:
                draw.rectangle((i, b + 2, i + 2, b + 5), (*light, rng.randint(120, 255)))
    # Reflected ridge, short ripples and a narrow band of sunlight.
    draw.bitmap((0, coast), ImageOps.flip(background.crop((0, coast - 210, w, coast))).convert("L"), (*sea, 170))
    for _ in range(2100):
        a, b = rng.randrange(w), rng.randint(coast, h)
        length = rng.randint(6, 26)
        warm = abs(a - x) < rng.randrange(88)
        color = light if warm else rng.choice((sea, top, haze))
        draw.line((a, b, a + length, b), (*color, rng.randint(15, 128)), width=rng.randint(1, 3))
    # Beacon and breakwater on the side opposite the sun.
    a = 1150 if x < 800 else 450
    step = 1 if a > 800 else -1
    draw.polygon(
        [
            (a - 94 * step, 605),
            (a - 41 * step, 568),
            (a + 62 * step, 564),
            (a + 540 * step, 587),
            (a + 550 * step, 613),
        ],
        sea,
    )
    draw.polygon([(a - 27, 578), (a - 14, 451), (a + 15, 451), (a + 28, 578)], sea)
    draw.rectangle((a - 24, 447, a + 24, 456), sea)
    draw.rectangle((a - 14, 425, a + 14, 446), light)
    draw.polygon([(a - 24, 424), (a, 405), (a + 24, 424)], sea)
    draw.line((a, 407, a, 385), sea, width=3)
    return background


def _reference(files):
    from io import BytesIO

    for name, data in files.items():
        if not name.startswith("reference-"):
            continue
        with Image.open(BytesIO(data), formats=["JPEG", "PNG", "WEBP"]) as image:
            if image.width * image.height > 40_000_000:
                raise ValueError
            image.draft("RGB", (1600, 900))
            return ImageOps.fit(ImageOps.exif_transpose(image).convert("RGB"), (1600, 900), Image.Resampling.LANCZOS)
    return None


def _frame(base, progress, size, motion, art):
    w, h = size
    dx, dy, side = motion
    t = 0.5 - 0.5 * sin(pi * (0.5 - progress))
    span = 1440 - round(200 * (t if side else 1 - t))
    left = (1600 - span) * (0.5 + (t - 0.5) * dx)
    upper = (900 - span * 9 / 16) * (0.5 + (t - 0.5) * dy)
    frame = base.resize(size, Image.Resampling.BILINEAR, box=(left, upper, left + span, upper + span * 9 / 16))
    if art:
        draw = ImageDraw.Draw(frame, "RGBA")
        # The sailboat moves in world coordinates, preserving its track during a camera move.
        cx = 630 + progress * 317
        cy = 665 + 2 * sin(6 * pi * progress)

        def p(x, y):
            return (round((x + cx - left) * w / span), round((y + cy - upper) * w / span))

        dark = (15, 29, 42)
        draw.polygon([p(-62, 0), p(67, -5), p(41, 15), p(-46, 13)], dark)
        draw.line([p(4, 0), p(4, -138)], dark, width=max(1, h // 225))
        draw.polygon([p(-57, -16), p(-2, -134), p(-2, -11)], (252, 209, 162, 240))
        draw.polygon([p(11, -113), p(56, -16), p(11, -9)], (244, 180, 127, 240))
        draw.line([p(-46, 12), p(-146, 16)], (255, 231, 191, 130), width=max(1, h // 320))
        for i in range(8):
            j = 17 + 4 * i
            shift = 11 * sin(i + 11 * progress)
            draw.line([p(-41 + i * 4 + shift, j), p(42 + shift, j)], (*dark, 126 - i * 9), width=max(1, h // 220))
    return frame


def render(spec: dict, files: dict[str, bytes], dest: Path) -> None:
    """Encode a silent local preview. Dialog remains an editable cue in the UI."""
    try:
        if spec["stage"] not in ("draft", "final") or not 2 <= spec["seconds"] <= 10:
            raise ValueError
        size = (640, 360) if spec["stage"] == "draft" else (1280, 720)
        total = spec["seconds"] * 24
        rng = Random(f"{spec['seed']}|{spec['prompt']}")
        motion = (rng.choice((-1, 1)) * rng.uniform(0.47, 0.98), rng.uniform(-0.7, 0.7), rng.randrange(2))
        source = _reference(files)
        art = source is None
        if art:
            source = _harbor(rng)
        with TemporaryDirectory(dir=dest.parent) as tmp:
            file = Path(tmp) / "animatic.mp4"
            with av.open(str(file), "w", format="mp4", options={"movflags": "+faststart"}) as movie:
                stream = movie.add_stream("libx264", rate=24)
                codec = stream.cctx
                codec.width, codec.height = size
                codec.pix_fmt = "yuv420p"
                codec.options = {
                    "threads": "2",
                    "preset": "veryfast",
                    "crf": "21" if spec["stage"] == "draft" else "18",
                }
                codec.max_b_frames = 0
                for i in range(total):
                    picture = _frame(source, i / (total - 1), size, motion, art)
                    movie.mux(stream.encode(av.VideoFrame.from_image(picture)))
                movie.mux(stream.encode(None))
            file.replace(dest)
    except (
        ValueError,
        KeyError,
        OSError,
        RuntimeError,
        IndexError,
        TypeError,
        Image.DecompressionBombError,
        SyntaxError,
    ):
        raise GeneratorError(NO_RENDER) from None
