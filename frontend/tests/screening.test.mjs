import assert from "node:assert/strict";
import test from "node:test";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { join, dirname } from "node:path";
import { base, launch } from "./browser.mjs";

const isolated = { skip: process.env.STUDIO_ISOLATED !== "yes" };

// The number is both printed for human inspection and encoded as high-contrast
// blocks for Chromium to read from the actual paused pixels (not its playhead).
function slate(label, frames, sound = false) {
  const file = join(dirname(process.env.TEST_VIDEO), label + ".mp4");
  execFileSync("../backend/.venv/bin/python", [
    "-c",
    String.raw`
from PIL import Image,ImageDraw,ImageFont
import subprocess,sys
from imageio_ffmpeg import get_ffmpeg_exe
file,label,count,sound=sys.argv[1:]
count=int(count)
args=[get_ffmpeg_exe(),"-loglevel","error","-y","-f","rawvideo","-pix_fmt","rgb24","-s","320x180","-r","24","-i","-"]
if sound=="yes":
    args.extend(["-f","lavfi","-i","sine=frequency=330:sample_rate=48000","-t",str(count/24),"-c:a","aac"])
args.extend(["-c:v","libx264","-threads","2","-preset","ultrafast","-pix_fmt","yuv420p",file])
font=ImageFont.load_default(size=32)
with subprocess.Popen(args,stdin=subprocess.PIPE) as proc:
    for i in range(count):
        img=Image.new("RGB",(320,180),"#203b34" if label=="cut-A" else "#2e2840")
        draw=ImageDraw.Draw(img)
        draw.text((24,40),f"{label}    {i:03d}",font=font,fill="white")
        for bit in range(8):
            x=32*bit+24
            draw.rectangle([x,104,x+25,128],fill="white" if (i>>bit)&1 else "black")
        proc.stdin.write(img.tobytes())
    proc.stdin.close()
    assert proc.wait()==0
`,
    file,
    label,
    String(frames),
    sound ? "yes" : "no",
  ]);
  return {
    name: label + ".mp4",
    mimeType: "video/mp4",
    buffer: readFileSync(file),
  };
}

async function setup(t, title, shots) {
  const browser = await launch();
  t.after(() => browser.close());
  const page = await browser.newPage({
    viewport: { width: 1440, height: 900 },
  });
  page.setDefaultTimeout(9000);
  const errors = [];
  page.on("pageerror", (e) => errors.push(e.message));
  const call = async (path, data, multipart) => {
    const res = await page.request.fetch(base + "api/v1/" + path, {
      method: data || multipart ? "POST" : "GET",
      data,
      multipart,
    });
    assert.ok(res.ok(), path + " " + (await res.text()).slice(0, 160));
    return res.json();
  };
  const { id, episode } = await call("projects", {
    title,
    first_episode: "站台",
  });
  const route = "episodes/" + episode + "/shots";
  let rev = 1;
  for (const [code, frames] of shots) {
    await call(route + "?revision=" + rev++, {
      镜号: code,
      净帧: frames,
      场: "S01",
      动作: "核对帧号",
      ...(rev === 2 ? { 场次: { title: "车站" } } : {}),
    });
  }
  const info = () => call("projects/" + id + "/reviews");
  const { shots: rows } = await info();
  async function add(index, clip) {
    const result = await call(
      route + "/" + rows[index].id + "/versions?slot=video&revision=" + rev++,
      undefined,
      { file: clip },
    );
    return result.version;
  }
  const button = (name) => page.getByRole("button", { name, exact: true });
  return {
    page,
    button,
    rows,
    add,
    info,
    errors,
    url: base + "?project=" + id + "&view=reviews&shot=" + rows[0].id,
  };
}

async function frameNumbers(locator) {
  return locator.evaluateAll((players) =>
    players.map((el) => {
      const canvas = document.createElement("canvas");
      canvas.width = 320;
      canvas.height = 180;
      const ctx = canvas.getContext("2d");
      ctx.drawImage(el, 0, 0, 320, 180);
      let index = 0;
      for (let bit = 0; bit < 8; bit++)
        if (ctx.getImageData(32 * bit + 36, 116, 1, 1).data[0] > 127)
          index |= 1 << bit;
      return index;
    }),
  );
}

async function decoded(page) {
  await page.waitForFunction(() => {
    const players = [...document.querySelectorAll(".monitors video")];
    return (
      players.length === 2 &&
      players.every((v) => !v.seeking && v.paused && v.readyState >= 2) &&
      Math.abs(players[0].currentTime - 1.5) < 0.002 &&
      Math.abs(players[1].currentTime - 1) < 0.002
    );
  });
  const frames = await frameNumbers(page.locator(".monitors video"));
  assert.ok(
    Math.abs(frames[0] - 36) <= 1 &&
      Math.abs(frames[1] - 24) <= 1 &&
      Math.abs(frames[0] - frames[1] - 12) <= 1,
    frames.join("/"),
  );
  return frames;
}

test(
  "C02 fixed A/B link restores both frame numbers and clears offset on take change",
  isolated,
  async (t) => {
    const { page, button, add, url, errors } = await setup(t, "同步对照", [
      ["B03", 60],
    ]);
    const one = await add(0, slate("cut-A", 60));
    const two = await add(0, slate("cut-B", 60));
    await page.goto(url + "&version=" + two);
    await button("版本对比").click();
    const offset = page.getByLabel("B 偏移（秒）");
    await offset.fill("0");
    await page
      .locator(".pairTools")
      .getByRole("button", { name: "减少数值" })
      .click();
    assert.equal(await offset.inputValue(), "-0.001");
    await offset.fill("0.5");
    await page.waitForFunction(() =>
      [...document.querySelectorAll(".monitors video")].every(
        (v) => v.readyState >= 1,
      ),
    );
    const left = page.locator(".monitors video").first();
    await left.evaluate((v) => v.play());
    await page.waitForFunction(
      () => document.querySelectorAll(".monitors video")[1].currentTime > 0.25,
    );
    await left.evaluate((v) => {
      v.pause();
      v.currentTime = 1.5;
    });
    t.diagnostic("Paused A/B frames " + (await decoded(page)).join("/"));
    await button("复制对比链接").click();
    const link = new URL(await page.locator(".pairLink input").inputValue());
    assert.equal(link.searchParams.get("compare"), one);
    assert.equal(link.searchParams.get("version"), two);
    assert.equal(link.searchParams.get("offsetMs"), "500");
    const three = await add(0, slate("cut-C", 48));
    await page.goto(link.href);
    t.diagnostic("Reopened A/B frames " + (await decoded(page)).join("/"));
    await page.screenshot({ path: "../.local/comparison-c2.png" });
    const choose = page.getByLabel("对比版 B");
    await choose.selectOption(three);
    assert.equal(await offset.inputValue(), "0");
    assert.equal(new URL(page.url()).searchParams.has("offsetMs"), false);
    await page.setViewportSize({ width: 320, height: 740 });
    assert.ok(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= innerWidth + 1,
      ),
    );
    await button("关闭对比").click();
    assert.equal(await page.locator(".monitors video").count(), 1);
    assert.deepEqual(errors, []);
  },
);

test(
  "C03 scene follows shot order through a timed gap, preserving the marked take and local note",
  isolated,
  async (t) => {
    const { page, button, rows, add, url, info, errors } = await setup(
      t,
      "整场回放",
      [
        ["B02", 24],
        ["A01", 12],
        ["B03", 48],
      ],
    );
    await add(0, slate("first", 24));
    const last = await add(2, slate("last", 48, true));
    await page.goto(url);
    await button("按场连看").click();
    const reel = page.locator(".sceneReel");
    const reelButton = (name) =>
      reel.getByRole("button", { name, exact: true });
    const current = reel.locator(".reelStrip [aria-current=true]");
    assert.match(await current.innerText(), /B02/);
    assert.match(await reel.locator(".reelClock").innerText(), /00:03\.500/);
    await reelButton("播放").click();
    await reel.locator(".noFilm").waitFor();
    assert.match(await current.innerText(), /A01/);
    assert.match(await reel.locator(".noFilm").innerText(), /00:00\.500/);
    assert.ok(await reelButton("标注意见").isDisabled());
    await page.waitForFunction(
      () =>
        document.querySelector(".reelTitle b")?.textContent.includes("B03") &&
        document.querySelector(".reelMedia video")?.currentTime > 0.12,
    );
    await reelButton("暂停").click();
    const player = reel.locator("video");
    assert.equal(await player.evaluate((v) => v.muted), false);
    await reelButton("原声").click();
    assert.equal(await player.evaluate((v) => v.muted), true);
    const seek = reel.getByLabel("整场进度");
    await seek.fill("2250");
    await page.waitForFunction(
      () =>
        Math.abs(
          document.querySelector(".reelMedia video")?.currentTime - 0.75,
        ) < 0.002,
    );
    assert.deepEqual(await reel.locator("output").allTextContents(), [
      "00:00.750",
      "00:02.250",
    ]);
    await reelButton("标注意见").click();
    await reel.getByLabel("连看意见").fill("核对车门声音");
    await page.setViewportSize({ width: 390, height: 844 });
    await reelButton("上一镜").click();
    assert.match(await current.innerText(), /A01/);
    await reelButton("回到标记").click();
    assert.match(await current.innerText(), /B03/);
    await page.waitForFunction(() => {
      const el = document.querySelector(".reelMedia video");
      return (
        el &&
        el.paused &&
        !el.seeking &&
        el.readyState >= 2 &&
        Math.abs(el.currentTime - 0.75) < 0.002
      );
    });
    const [frame] = await frameNumbers(player);
    assert.ok(Math.abs(frame - 18) <= 1, "Scene frame " + frame);
    t.diagnostic("Returned to frame " + frame);
    await page.screenshot({ path: "../.local/reel-c3-mobile.png" });
    assert.ok(
      await page
        .locator("dialog")
        .evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
    );
    await reelButton("保存意见").click();
    const marker = reel.locator(".reelMarker");
    await marker.waitFor();
    const data = (await info()).shots;
    const events = data
      .find((s) => s.id === rows[2].id)
      .videos.find((v) => v.id === last).events;
    assert.equal(events.length, 1);
    assert.equal(events[0].time_ms, 750);
    assert.equal(events[0].message, "核对车门声音");
    assert.equal(data[0].videos[0].events.length, 0);
    await reel.locator(".reelStrip button").last().click();
    await marker.click();
    assert.deepEqual(await reel.locator("output").allTextContents(), [
      "00:00.750",
      "00:02.250",
    ]);
    await reel.getByLabel("连看版本").selectOption("active");
    await reel.locator(".noFilm").waitFor();
    await button("关闭").click();
    await button("Switch to English").click();
    await button("Play scene").click();
    await page.setViewportSize({ width: 320, height: 720 });
    assert.ok(
      await page
        .locator("dialog")
        .evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
    );
    assert.deepEqual(errors, []);
  },
);
