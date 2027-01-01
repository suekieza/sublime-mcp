import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || "msedge" });
try {
  const page = await browser.newPage({ viewport: { width: 520, height: 695 } });
  page.setDefaultTimeout(4500);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("request", (request) => {
    if (!request.url().startsWith("file:")) errors.push(request.url());
  });
  await page.addInitScript(() => {
    const state = {
      repo: "/work/sublime_mcp", branch: "OS_Updates", oid: "23fd3413ac",
      sync: { target: "origin/OS_Updates", ahead: 3, behind: 2 },
      groups: {
        Conflicts: { count: 0, files: [] },
        Staged: { count: 1, files: [["M", "scripts/install_assistant.py"]] },
        Unstaged: { count: 1, files: [["M", "README.md"]] },
      },
      provider: "Codex", revision: 1, draft: !!location.search,
    };
    window.snapshot = state;
    window.requests = [];
    Object.defineProperty(navigator, "clipboard", { value: {
      async writeText(text) { window.copied = text; },
    }});
    window.pywebview = { api: {
      async perform(action, data) {
        window.requests.push(action);
        if (action === "preview") return { ...state, page: 0, pages: 1,
          diff: "diff --git a/scripts/install_assistant.py b/scripts/install_assistant.py\n@@ -3,3 +3,3 @@\n def install():\n-    add_chat()\n+    add_merge_menus()\n     save()" };
        if (action === "generate") {
          if (data.revision !== state.revision) throw new Error("Stale preview");
          return { text: "Add Merge menu commands\n\nExpose staged commit drafting and branch inspection." };
        }
        if (action === "incoming") return { ...state, commits: ["123abcd Update settings"] };
        return { ...state };
      },
      async progress() { return ""; },
    }};
  });
  const url = new URL("../../build/assistant_ui/merge.html", import.meta.url).href;
  const click = (name) => page.getByRole("button", { name }).click();
  await page.goto(url);
  await page.getByText("Branches have diverged").waitFor();
  await click("2 incoming");
  await page.getByText("123abcd Update settings").waitFor();
  await click("Commit draft");
  await page.getByLabel("Staged diff").waitFor();
  assert.equal(await page.evaluate(() => window.requests.includes("generate")), false);
  await click("Generate draft");
  const message = page.getByLabel("Commit message");
  await page.waitForFunction(() => document.querySelector("textarea")?.value.includes("Add Merge"));
  await message.fill("User edits\n\nKeep my body.");
  await click("Generate draft");
  await click("Keep editing");
  await click("Branch");
  await click("Commit draft");
  await click("Copy message");
  assert.equal(await page.evaluate(() => window.copied), "User edits\n\nKeep my body.");
  assert.ok(await page.locator(".handoff").evaluate((el) => el.getBoundingClientRect().bottom <= innerHeight));
  await page.evaluate(() => window.snapshot.revision++);
  await click("Refresh");
  await page.getByText("Review latest diff").waitFor();
  assert.equal(await message.inputValue(), "User edits\n\nKeep my body.");
  await click("Review latest diff");
  for (const width of [360, 540, 760]) {
    await page.setViewportSize({ width, height: 700 });
    await page.getByLabel("Staged diff").waitFor();
    assert.ok(await page.evaluate(() => {
      const panel = document.querySelector(".scroll");
      return panel.scrollWidth <= panel.clientWidth && document.body.scrollWidth <= innerWidth;
    }));
  }
  await page.goto(url + "?draft");
  await page.getByLabel("Staged diff").waitFor();
  assert.deepEqual(errors, []);
  console.log("Merge inspection, preview, editing, copy and stale draft checks passed.");
} finally {
  await browser.close();
}
