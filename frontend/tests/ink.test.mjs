import { execFileSync } from "node:child_process";
import { dirname, join } from "node:path";
import { readFileSync } from "node:fs";
import assert from "node:assert/strict";
import test from "node:test";
import { setTimeout as delay } from "node:timers/promises";
import { base, launch } from "./browser.mjs";

// The square pupil lives inside the original frame. Its natural aspect
// ratio differs from the browser's 16:9 box and changes between takes.
function targetClip(width, height, x, y) {
  const name = "pupil-" + width + ".mp4";
  const file = join(dirname(process.env.TEST_VIDEO), name);
  // Encode frame numbers in seven white blocks in the top row.
  const slate = Array.from(
    { length: 7 },
    (_, i) =>
      "drawbox=x=" +
      (12 + 20 * i) +
      ":y=8:w=14:h=14:c=white:t=fill:enable='bitand(n," +
      2 ** i +
      ")'",
  ).join(",");
  execFileSync("../backend/.venv/bin/python", [
    "-c",
    String.raw`
from imageio_ffmpeg import get_ffmpeg_exe
import subprocess,sys
subprocess.run([get_ffmpeg_exe(),"-y","-loglevel","error","-f","lavfi","-i",sys.argv[1],"-t","3","-c:v","libx264","-threads","2","-pix_fmt","yuv420p",sys.argv[2]], check=True)
`,
    `color=0x334744:s=${width}x${height}:r=24,drawbox=x=${x - 12}:y=${y - 6}:w=24:h=12:c=white:t=fill,drawbox=x=${x - 4}:y=${y - 4}:w=8:h=8:c=black:t=fill,${slate}`,
    file,
  ]);
  return { name, buffer: readFileSync(file), mimeType: "video/mp4" };
}

function readFrame(video) {
  return video.evaluate((el) => {
    const canvas = document.createElement("canvas");
    canvas.width = el.videoWidth;
    canvas.height = el.videoHeight;
    const ctx = canvas.getContext("2d");
    ctx.drawImage(el, 0, 0);
    let frame = 0;
    for (let i = 0; i < 7; i++)
      if (ctx.getImageData(19 + 20 * i, 15, 1, 1).data[0] > 130)
        frame |= 1 << i;
    return frame;
  });
}

test(
  "E04 video drawings survive zoom, orientation and keyboard wipe without crossing sides",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const page = await browser.newPage({
      viewport: { width: 1440, height: 956 },
      hasTouch: true,
    });
    page.setDefaultTimeout(10000);
    const errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    const request = async (url, data, multipart) => {
      const res = await page.request.fetch(base + "api/v1/" + url, {
        method: data || multipart ? "POST" : "GET",
        data,
        multipart,
      });
      assert.ok(res.ok(), (await res.text()).slice(0, 120));
      return res.json();
    };
    const { id, episode } = await request("projects", {
      title: "画批复核",
      first_episode: "横竖构图",
    });
    const shotPath = "episodes/" + episode + "/shots";
    await request(shotPath + "?revision=1", {
      镜号: "E04",
      净帧: 72,
      场: "E",
      场次: { title: "眼神" },
      动作: "检查眼神位置",
    });
    const sid = (await request("projects/" + id + "/reviews")).shots[0].id;
    const path = shotPath + "/" + sid + "/versions";
    const add = async (rev, file) =>
      (
        await request(path + "?revision=" + rev + "&slot=video", undefined, {
          file,
        })
      ).version;
    const b = await add(2, targetClip(320, 180, 224, 72));
    const a = await add(3, targetClip(180, 320, 60, 160));
    await request(path + "/" + b + "/reviews?revision=4", {
      action: "意见",
      message: "核对横版",
      time_ms: 750,
      drawing: {
        strokes: [
          {
            tool: "ellipse",
            color: "mint",
            points: [
              [0.6, 0.3],
              [0.8, 0.5],
            ],
          },
        ],
      },
    });
    const button = (name) => page.getByRole("button", { name, exact: true });
    const url =
      base + "?project=" + id + "&view=reviews&shot=" + sid + "&version=" + a;
    await page.goto(url);
    await button("版本对比").click();
    const monitors = page.locator(".monitors");
    const video = monitors.locator(".monitorA video");
    const ink = monitors.locator(".monitorA .inkSheet");
    const pupil = ink.locator("ellipse");
    const other = monitors.locator(".monitorB .inkSheet ellipse");
    const decoded = () =>
      page.waitForFunction(() => {
        const items = [...document.querySelectorAll(".monitors video")];
        return (
          items.length === 2 &&
          items.every(
            (v) =>
              v.paused &&
              !v.seeking &&
              v.readyState >= 2 &&
              Math.abs(v.currentTime - 0.75) < 0.002,
          )
        );
      });
    await page.waitForFunction(
      () => document.querySelector(".monitorA video")?.videoWidth === 180,
    );
    await video.evaluate((el) => {
      el.currentTime = 0.75;
    });
    await decoded();
    await page.getByLabel("B 版画批").selectOption({ index: 1 });
    await other.waitFor();
    await button("画面批注 · A").click();
    await ink.waitFor();
    await decoded();
    const drag = async (x, y, u, v) => {
      await page.mouse.move(x, y);
      await page.mouse.down();
      await page.mouse.move(u, v, { steps: 10 });
      await page.mouse.up();
    };
    await monitors.scrollIntoViewIfNeeded();
    const box = await ink.boundingBox();
    assert.ok(box.width < (await video.boundingBox()).width * 0.75);
    const x = box.x + box.width / 3,
      y = box.y + box.height / 2;
    await drag(
      x - box.width / 8,
      y - box.height / 12,
      x + box.width / 8,
      y + box.height / 12,
    );
    await pupil.waitFor();
    async function alignment() {
      await page.evaluate(
        () =>
          new Promise((resolve) =>
            requestAnimationFrame(() => requestAnimationFrame(resolve)),
          ),
      );
      const offsets = await monitors.evaluate((el) =>
        [...el.querySelectorAll("figure")].map((frame, i) => {
          const rect = frame.querySelector("video").getBoundingClientRect();
          const svg = frame
            .querySelector(".inkSheet ellipse")
            .getBoundingClientRect();
          const ratio = i === 0 ? 180 / 320 : 320 / 180;
          const w = Math.min(rect.width, rect.height * ratio),
            h = w / ratio;
          return Math.hypot(
            svg.x +
              svg.width / 2 -
              (rect.x + rect.width / 2 + w * (i === 0 ? -1 / 6 : 0.2)),
            svg.y +
              svg.height / 2 -
              (rect.y + rect.height / 2 + h * (i === 0 ? 0 : -0.1)),
          );
        }),
      );
      t.diagnostic(
        "Displayed annotation offset (A, B) px " +
          offsets.map((x) => x.toFixed(2)).join(", "),
      );
      assert.ok(
        offsets.length === 2 && offsets.every((d) => d <= 2),
        offsets.join("/"),
      );
      assert.ok(
        await page.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth + 1,
        ),
      );
    }
    await alignment();
    await page.getByLabel("缩放").selectOption("1.5");
    await alignment();
    await button("划像").click();
    await alignment();
    const slider = page.getByRole("slider", { name: "划像分界线" });
    const bar = await slider.boundingBox();
    const rect = await video.boundingBox();
    const frame = await monitors
      .locator(".monitorA .monitorFrame")
      .boundingBox();
    assert.ok(frame.width < rect.width);
    await drag(
      bar.x + bar.width / 2,
      bar.y + bar.height / 2,
      frame.x + 0.65 * frame.width,
      bar.y + bar.height / 2,
    );
    assert.equal(await slider.getAttribute("aria-valuenow"), "65");
    await slider.press("ArrowLeft");
    assert.equal(await slider.getAttribute("aria-valuenow"), "64");
    const text = page.getByRole("textbox", { name: "审核意见" });
    await text.fill("眼神");
    await text.press("Space");
    await text.press("ArrowLeft");
    assert.equal(await slider.getAttribute("aria-valuenow"), "64");
    await decoded();
    await button("划像").scrollIntoViewIfNeeded();
    await slider.press("Home");
    assert.equal(await slider.getAttribute("aria-valuenow"), "5");
    // The SVG stays mounted but is clipped with A. Drawing on B must not add
    // any strokes to A, even when the two videos overlap completely.
    const center = await pupil.boundingBox();
    await drag(center.x, center.y, center.x + 12, center.y + 10);
    assert.equal(await pupil.count(), 1);
    for (let i = 0; i < 5; i++) await slider.press("Shift+ArrowRight");
    assert.equal(await slider.getAttribute("aria-valuenow"), "55");
    await alignment();
    await page.screenshot({ path: "../.local/ink-wipe.png" });
    await page.setViewportSize({ width: 390, height: 844 });
    await alignment();
    // Exercise native touch input on both the wipe handle and the SVG.
    const cdp = await page.context().newCDPSession(page);
    const gesture = async (x, y, dx, dy) => {
      const send = (type, touchPoints = []) =>
        cdp.send("Input.dispatchTouchEvent", { type, touchPoints });
      await send("touchStart", [{ x, y }]);
      for (let i = 1; i <= 5; i++)
        await send("touchMove", [{ x: x + (dx * i) / 5, y: y + (dy * i) / 5 }]);
      await send("touchEnd");
    };
    await slider.scrollIntoViewIfNeeded();
    const handle = await slider.boundingBox();
    await gesture(
      handle.x + handle.width / 2,
      handle.y + handle.height / 2,
      62,
      0,
    );
    assert.ok(Number(await slider.getAttribute("aria-valuenow")) > 65);
    // Tool selection may scroll the drawing surface out of the viewport.
    // CDP touch coordinates are absolute and, unlike tap(), never auto-scroll.
    const draw = async (dx, dy) => {
      await decoded();
      await pupil.evaluate((el) =>
        el.scrollIntoView({
          block: "center",
          inline: "center",
          behavior: "instant",
        }),
      );
      const point = await pupil.evaluate(
        (el, [dx, dy]) => {
          const box = el.getBoundingClientRect();
          const x = box.left + (box.width - dx) / 2;
          const y = box.top + (box.height - dy) / 2;
          const svg = el.ownerSVGElement;
          const hit = (u, v) => document.elementFromPoint(u, v) === svg;
          return { x, y, onA: hit(x, y) && hit(x + dx, y + dy) };
        },
        [dx, dy],
      );
      assert.ok(
        point.onA,
        "The entire stroke must land on the A drawing surface",
      );
      await gesture(point.x, point.y, dx, dy);
    };
    await button("箭头").tap();
    await page
      .locator('.inkTools button[aria-label="箭头"][aria-pressed="true"]')
      .waitFor();
    await button("珊瑚红").tap();
    await page
      .locator('.inkTools button[aria-label="珊瑚红"][aria-pressed="true"]')
      .waitFor();
    await draw(24, 28);
    await ink.locator("path").waitFor();
    await button("撤销上一笔").tap();
    await ink.locator("path").waitFor({ state: "detached" });
    assert.equal(
      await pupil.count(),
      1,
      "One tap must undo only the last stroke",
    );
    await button("画笔").tap();
    await page
      .locator('.inkTools button[aria-label="画笔"][aria-pressed="true"]')
      .waitFor();
    await draw(-18, -12);
    await ink.locator("polyline").waitFor();
    await page.screenshot({ path: "../.local/ink-mobile.png" });
    await button("撤销上一笔").tap();
    await ink.locator("polyline").waitFor({ state: "detached" });
    assert.equal(
      await pupil.count(),
      1,
      "One tap must undo only the last stroke",
    );
    await cdp.detach();
    await page.setViewportSize({ width: 844, height: 390 });
    await alignment();
    await button("并排").click();
    await alignment();
    await button("完成绘制 · A").click();
    await button("添加意见").click();
    const replay = page.locator(".history button", { hasText: "查看画批" });
    await replay.waitFor();
    const [v2, v1] = (await request("projects/" + id + "/reviews")).shots[0]
      .videos;
    assert.equal(v2.id, a);
    assert.equal(v1.id, b);
    assert.equal(v2.events.length, 1);
    assert.equal(v1.events.length, 1);
    assert.equal(v2.events[0].time_ms, 750);
    assert.equal(v2.events[0].drawing.strokes.length, 1);
    assert.equal(v2.events[0].drawing.strokes[0].color, "amber");
    assert.equal(v1.events[0].drawing.strokes[0].color, "mint");
    // The first frame of an HLS stream may be shifted by B-frame reordering.
    // Verify the displayed pixels survive an HLS-to-source annotation switch.
    for (
      let i = 0;
      !(await request("versions/" + a + "/playback")).renditions?.length;
      i++
    ) {
      assert.ok(i < 100, "Expected a playable HLS proxy");
      await delay(300);
    }
    await page.goto(url);
    await page.getByLabel("播放清晰度").waitFor();
    assert.equal(await page.getByLabel("播放清晰度").inputValue(), "auto");
    await page.waitForFunction(
      () => document.querySelector(".monitorA video")?.readyState >= 2,
    );
    await video.evaluate((el) => {
      el.currentTime = 1.518;
    });
    const pausedFrame = async () => {
      await page.waitForFunction(() => {
        const v = document.querySelector(".monitorA video");
        return (
          v?.paused && !v.seeking && v.readyState >= 2 && v.currentTime > 1
        );
      });
      return readFrame(video);
    };
    const before = await pausedFrame();
    await button("画面批注").click();
    await page.waitForFunction(
      (asset) =>
        document
          .querySelector(".monitorA video")
          ?.currentSrc.endsWith("/assets/" + asset),
      v2.asset,
    );
    const after = await pausedFrame();
    t.diagnostic("HLS / original frame " + before + " / " + after);
    assert.ok(before > 30 && before < 38 && Math.abs(before - after) <= 1);
    await page.goto(url);
    await page.locator(".history button", { hasText: "查看画批" }).click();
    await pupil.waitFor();
    await page.waitForFunction(
      () =>
        Math.abs(document.querySelector(".monitorA video").currentTime - 0.75) <
        0.002,
    );
    const timeline = page.getByRole("slider", { name: "当前版本进度" });
    await timeline.press("PageDown");
    await pupil.waitFor({ state: "detached" });
    assert.ok(await video.evaluate((el) => el.paused));
    await page.goto(url + "&atMs=750&ink=" + v2.events[0].id);
    await pupil.waitFor();
    await page.setViewportSize({ width: 320, height: 740 });
    await button("Switch to English").click();
    await button("Compare takes").click();
    await button("Wipe").click();
    await page.getByRole("slider", { name: "Wipe divider" }).focus();
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
    );
    assert.deepEqual(errors, []);
  },
);
