import test from "node:test";
import assert from "node:assert/strict";
import { pathToFileURL } from "node:url";
import { sample, launch, base, root } from "./browser.mjs";

test(
  "V10 desktop and mobile match the original delivery",
  { skip: !sample || !root || !process.env.TEST_COOKIE },
  async (t) => {
    const browser = await launch();
    t.after(() => browser.close());
    const pages = await Promise.all(
      [
        pathToFileURL(root + "/交付/分镜审片台.html").href,
        base + "?board=" + sample.board + "&original=1",
      ].map(async (url) => {
        const page = await browser.newPage();
        await page.goto(url);
        await page.waitForSelector("#view .mono");
        return page;
      }),
    );
    for (const viewport of [
      { width: 1330, height: 945 },
      { width: 393, height: 852 },
    ]) {
      for (const code of sample.visual) {
        const [expected, actual] = await Promise.all(
          pages.map(async (page, i) => {
            await page.setViewportSize(viewport);
            await page.selectOption("#scene", code.slice(0, 2));
            await page
              .locator("#chips button")
              .filter({ hasText: new RegExp("^" + code + "$") })
              .click();
            await page.evaluate(async () => {
              window.scrollTo(0, 0);
              await Promise.all([...document.images].map((im) => im.decode()));
              await document.fonts.ready;
            });
            await page.mouse.move(0, 0);
            return page.screenshot({
              fullPage: true,
              path:
                "test-results/" +
                viewport.width +
                "-" +
                code +
                "-" +
                i +
                ".png",
            });
          }),
        );
        assert.ok(
          expected.equals(actual),
          code + " at " + viewport.width + "px",
        );
      }
    }
  },
);
