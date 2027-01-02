import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || "msedge" });
try {
  const page = await browser.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("request", (request) => {
    if (!request.url().startsWith("file:")) errors.push(request.url());
  });
  page.setDefaultTimeout(4500);
  const button = (name) => page.getByRole("button", { name, exact: true });
  const click = (name) => button(name).click();
  const editor = page.getByRole("textbox", { name: "Message" });
  await page.goto(new URL("../../build/assistant_ui/demo.html", import.meta.url).href);
  await editor.waitFor();
  assert.equal(await page.title(), "Text Assistant · Offline preview");
  assert.equal(await page.locator("h1").innerText(), "Text Assistant");
  assert.equal(await editor.getAttribute("spellcheck"), "true");

  for (const [width, height] of [
    [360, 520],
    [390, 700],
    [550, 720],
    [714, 850],
    [1440, 860],
  ]) {
    await page.setViewportSize({ width, height });
    const clipped = await page.evaluate(() =>
      Array.from(
        document.querySelectorAll(
          ".top,.models,.context,.mode,.actions,.decisions,.diff,.tools,main",
        ),
      )
        .filter(
          (el) =>
            el.scrollWidth > el.clientWidth + 1 ||
            (el.getBoundingClientRect().bottom > innerHeight && !el.closest(".transcript")),
        )
        .map((el) => el.className || el.tagName),
    );
    assert.deepEqual(clipped, [], "Clipped at width " + width + ": " + clipped);
  }
  assert.equal(await button("Apply Approved").isEnabled(), false);
  await click("Approve");
  assert.equal(await page.locator(".changed").count(), 0);
  await page.getByRole("radio", { name: /Read-only/ }).check();
  assert.equal(await button("Apply Approved (1)").isEnabled(), false);
  await page.getByRole("radio", { name: /Edit/ }).check();
  await click("Approved");
  assert.equal(await button("Apply Approved").isEnabled(), false);
  await click("Approve");
  await click("Apply Approved (1)");
  assert.equal(await page.locator(".changed").count(), 5);
  await editor.fill("Remember this draft");
  await click("New Chat");
  assert.equal(await editor.inputValue(), "");
  await click("Refactor");
  await click("Skip");
  assert.equal(await page.locator(".changed").count(), 0);
  await click("Remove selection");
  assert.equal(await button("Explain").isEnabled(), false);
  await click("Attach sample selection");
  await click("History");
  await page.getByRole("button", { name: /Chat 1 ·/ }).click();
  assert.equal(await editor.inputValue(), "Remember this draft");
  await page.getByLabel("Provider").selectOption("OpenAI");
  assert.equal(await page.getByLabel("Model").inputValue(), "gpt-4.1");
  await editor.press("Control+Enter");
  await click("Stop");
  await page.waitForTimeout(850);
  assert.equal(await page.locator("article").count(), 3);
  await click("Explain");
  await page.getByText(/preserves the original exception/).waitFor();
  await click("Settings");
  const help = page.getByRole("link", { name: "Help" });
  assert.equal(
    await help.evaluate((link) => link.href),
    "https://github.com/suekieza/sublime-mcp/blob/main/README.md",
  );
  await page.getByLabel(/Enter to send/).check();
  await page.keyboard.press("Escape");
  await editor.fill("Sample");
  await editor.press("Enter");
  await button("Stop").waitFor();
  await click("Stop");
  await click("More options");
  await click("Open fresh example");
  await click("Remove selection");
  await click("Discard edit and detach");
  assert.equal(await page.getByRole("radio", { name: /Read-only/ }).isChecked(), true);
  assert.deepEqual(errors, []);
  console.log("Offline preview checks passed.");

  // Drive the connected page with controlled snapshots, without a real provider.
  await page.addInitScript(() => {
    let resolve;
    const messages = [
      ["You", "Change red"],
      ["Assistant", "Update color"],
    ];
    const state = {
      revision: 1,
      epoch: 0,
      text: "",
      provider: "Codex",
      providers: ["Codex"],
      route: "CLI",
      model: "CLI default",
      scope: "Selection",
      scopes: ["Selection"],
      title: "colors.py",
      mode: "Mode",
      messages,
      review: {
        diff: "-red\n+pink",
        index: 0,
        total: 1,
        approved: 0,
        canFollowUp: false,
      },
    };
    let first = true;
    let previous;
    window.sent = [];
    window.sendDockState = (docked) => resolve({ docked });
    window.pywebview = {
      api: {
        receive() {
          if (first) {
            first = false;
            return Promise.resolve(structuredClone(state));
          }
          return new Promise((r) => {
            resolve = r;
          });
        },
        send({ action, text }) {
          if (action === "Draft") return;
          window.sent.push(action);
          state.revision++;
          if (action === "Attach") {
            previous = state.review;
            state.review = {
              diff: "",
              index: 0,
              total: 0,
              approved: 0,
              canFollowUp: true,
              otherTargets: [{ title: "colors.py", pending: true, approved: 0 }],
            };
            state.title = "other.py";
          } else if (action === "Target0") {
            state.review = previous;
            state.title = "colors.py";
          } else if (action === "Approve") {
            state.review.index = 1;
            state.review.approved++;
            state.review.canFollowUp = true;
            if (state.review.approved === 2) state.review.diff = "-red\n+navy";
          } else if (action === "Send") {
            state.epoch++;
            messages.push(["You", text], ["Assistant", "Update again"]);
            Object.assign(state.review, { diff: "-pink\n+navy", index: 0, canFollowUp: false });
          } else if (action === "Apply") {
            state.review = null;
            messages.push(["Status", "Applied both edits"]);
          }
          resolve(structuredClone(state));
        },
      },
    };
  });
  await page.goto(new URL("../../build/assistant_ui/assistant.html", import.meta.url).href);
  assert.equal(await page.title(), "Text Assistant");
  assert.equal(await page.locator("h1").innerText(), "Text Assistant");
  assert.equal(await editor.getAttribute("spellcheck"), "true");
  assert.equal(await page.locator("nav .dock").count(), 0);
  await page.evaluate(() => window.sendDockState(false));
  await button("Dock").waitFor();
  await page.evaluate(() => window.sendDockState(true));
  await button("Float").waitFor();
  await editor.fill("A change for another file");
  await click("Settings");
  assert.equal(await button("Help").getAttribute("title"), "Open README.md on GitHub");
  await click("Help");
  assert.equal(await page.getByRole("dialog").count(), 0);
  assert.equal(await editor.inputValue(), "A change for another file");
  await click("Attach");
  await page.getByText("other.py", { exact: true }).waitFor();
  assert.equal(await editor.inputValue(), "A change for another file");
  assert.equal(await button("Send").isEnabled(), true);
  assert.equal(await page.locator(".decisions .apply").count(), 0);
  await page.getByRole("button", { name: /colors.py.*Pending/ }).click();
  await click("Approve");
  await button("Apply approved (1)").waitFor();
  assert.equal(await button("Attach").isEnabled(), true);
  await editor.fill("Change pink to navy");
  assert.equal(await button("Send").isEnabled(), true);
  await editor.press("Control+Enter");
  await page.getByText("-pink", { exact: true }).waitFor();
  await click("Approve");
  await button("Apply all approved (2)").waitFor();
  assert.equal(await page.getByText("-red", { exact: true }).isVisible(), true);
  await click("Apply all approved (2)");
  await page.getByText("Applied both edits").waitFor();
  assert.deepEqual(await page.evaluate(() => window.sent), [
    "Help",
    "Attach",
    "Target0",
    "Approve",
    "Send",
    "Approve",
    "Apply",
  ]);
  assert.deepEqual(errors, []);
  console.log("Connected multi-request review checks passed.");
} finally {
  await browser.close();
}
