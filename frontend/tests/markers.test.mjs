import assert from "node:assert/strict";
import test from "node:test";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { base, launch } from "./browser.mjs";

function clip(vfr) {
  const file = join(
    dirname(process.env.TEST_VIDEO),
    vfr ? "vfr.mp4" : "df.mp4",
  );
  const ffmpeg = execFileSync("../backend/.venv/bin/python", [
    "-c",
    "from imageio_ffmpeg import get_ffmpeg_exe;print(get_ffmpeg_exe())",
  ])
    .toString()
    .trim();
  execFileSync(ffmpeg, [
    "-loglevel",
    "error",
    "-f",
    "lavfi",
    "-i",
    "testsrc2=size=320x180:rate=30000/1001:duration=3",
    ...(vfr
      ? ["-vf", "setpts='if(lt(N,45),N,2*N-45)'", "-fps_mode", "vfr"]
      : ["-timecode", "01:00:59;29"]),
    "-threads",
    "1",
    "-c:v",
    "libx264",
    "-pix_fmt",
    "yuv420p",
    file,
  ]);
  return {
    name: "source.mp4",
    mimeType: "video/mp4",
    buffer: readFileSync(file),
  };
}

test(
  "E05 export one take, validate DF start, and limit VFR to milliseconds",
  { skip: process.env.STUDIO_ISOLATED !== "yes" },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const page = await browser.newPage({
      viewport: { width: 1440, height: 900 },
    });
    page.setDefaultTimeout(9000);
    const errors = [];
    page.on("pageerror", (err) => errors.push(err.message));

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
      title: "剪辑标记",
      first_episode: "海港",
    });
    const route = "episodes/" + episode + "/shots";
    await call(route + "?revision=1", {
      镜号: "A01",
      净帧: 90,
      场: "S01",
      场次: { title: "码头" },
      动作: "核对时码",
    });
    const {
      shots: [shot],
    } = await call("projects/" + id + "/reviews");
    const versions = route + "/" + shot.id + "/versions";
    const button = (name) => page.getByRole("button", { name, exact: true });
    const dialog = page.getByRole("dialog");
    const open = async (vfr, revision, notes, label) => {
      const { version } = await call(
        versions + "?slot=video&revision=" + revision,
        undefined,
        { file: clip(vfr) },
      );
      for (const [time_ms, message] of notes)
        await call(
          versions + "/" + version + "/reviews?revision=" + (revision + 1),
          { action: "意见", time_ms, message },
        );
      await page.goto(
        base +
          "?project=" +
          id +
          "&view=reviews&shot=" +
          shot.id +
          "&version=" +
          version,
      );
      await button(label).click();
      await dialog.locator("li").first().waitFor();
    };
    const download = async (label, ext) => {
      const [file] = await Promise.all([
        page.waitForEvent("download"),
        button(label).click(),
      ]);
      assert.ok(file.suggestedFilename().endsWith(ext));
      return readFileSync(await file.path(), "utf8");
    };

    await open(
      false,
      2,
      [
        [0, "入点"],
        [1502, "调整衔接"],
        [2970, "出点"],
      ],
      "导出标记",
    );
    const samples = dialog.locator("li code");
    assert.deepEqual(await samples.allTextContents(), [
      "01:00:59;29",
      "01:01:01;16",
      "01:01:03;00",
    ]);
    const input = dialog.getByRole("textbox");
    await input.fill("01:01:00;00");
    assert.ok(await button("导出 CSV").isDisabled());
    await button("更新预览").click();
    await dialog.getByRole("alert").waitFor();
    await input.fill("02:00:00;00");
    await button("更新预览").click();
    await dialog.getByText("02:00:00;00", { exact: true }).waitFor();
    assert.match(await download("导出 CSV", ".csv"), /02:00:01;15.*调整衔接/);
    const timeline = JSON.parse(await download("导出 OTIO", ".otio"));
    const marks = timeline.tracks.children[0].children[0].markers;
    assert.deepEqual(
      marks.map(
        (m) =>
          m.marked_range.start_time.value - timeline.global_start_time.value,
      ),
      [0, 45, 89],
    );
    await page.keyboard.press("Escape");
    await dialog.waitFor({ state: "hidden" });

    await page.evaluate(() =>
      localStorage.setItem("drama-studio.locale", "en"),
    );
    await page.setViewportSize({ width: 390, height: 844 });
    await open(true, 3, [[1300, "仅毫秒"]], "Export markers");
    assert.ok(await button("Export OTIO").isDisabled());
    assert.equal(await samples.first().textContent(), "1300 ms");
    assert.equal(
      await dialog.evaluate((el) => el.scrollWidth <= el.clientWidth),
      true,
    );
    const csv = await download("Export CSV", ".csv");
    assert.match(csv, /1300,.*ms,.*仅毫秒/);
    assert.doesNotMatch(csv, /调整衔接/);
    assert.deepEqual(errors, []);
  },
);
