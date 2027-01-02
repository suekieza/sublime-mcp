import assert from "node:assert/strict";
import { chromium } from "playwright-core";

const browser = await chromium.launch({ channel: process.env.BROWSER_CHANNEL || "msedge" });
try {
  const page = await browser.newPage({ viewport: { width: 1672, height: 890 } });
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("request", (request) => {
    if (!request.url().startsWith("file:")) errors.push(request.url());
  });
  page.setDefaultTimeout(4000);
  await page.addInitScript(() => {
    const credentials = Object.fromEntries(
      ["OpenAI", "OpenRouter", "Gemini", "Anthropic"].map((name) => [
        name,
        { source: "Missing", variable: name.toUpperCase() + "_API_KEY" },
      ]),
    );
    const diagnostics = {
      versions: {
        Codex: "codex-cli 0.180.0",
        "Claude Code": "Not installed",
        OpenCode: "Not installed",
        Pi: "Not installed",
      },
      credentials,
      models: { "qwen3:4b": "2.50 GB", "qwen3:8b": "5.00 GB" },
      text: "AGENTS\nAssistant Direct    Built in\nCodex               Installed (v0.180.0)\n  CLI login         Active\nClaude Code         Not installed\nOpenCode            Not installed\nPi                  Not installed\n\nDEPENDENCIES\nnpm    Not found\nGit    C:\\Program Files\\Git\\cmd\\git.exe\n\nAPI CREDENTIALS\nOpenAI        OPENAI_API_KEY missing\nOpenRouter    OPENROUTER_API_KEY missing\nGemini        GEMINI_API_KEY missing\nAnthropic     ANTHROPIC_API_KEY missing\n\nLOCAL MODELS\nqwen3:4b    2.50 GB\nqwen3:8b    5.00 GB",
      updates: "Codex    npm latest 0.180.0",
    };
    window.sent = [];
    window.pywebview = {
      api: {
        async initial() {
          return {
            profile: { name: "Ollama", model: "qwen3:4b" },
            agents: {
              Codex: "@openai/codex",
              "Claude Code": "claude-code",
              OpenCode: "opencode-ai",
              Pi: "pi",
            },
            direct: ["Ollama", ...Object.keys(credentials), "Compatible"],
            efforts: ["low", "medium", "high"],
            modes: ["Cloud allowed", "Ask before sharing", "Local only"],
            policy: "Cloud allowed",
            canStoreKeys: !location.search,
            credentials,
          };
        },
        async perform(action, data) {
          window.sent.push(action);
          if (action === "diagnostics" || action === "updates")
            return { ...diagnostics, updates: action === "updates" ? diagnostics.updates : "" };
          if (action === "privacy") return { policy: data.mode };
          if (action === "save") return { profile: data.profile };
          if (action === "credential") {
            credentials[data.name].source = data.remove ? "Missing" : "Windows";
            return { credentials: { ...credentials } };
          }
          if (action === "test") return { text: "Basic chat · Passed" };
          if (action === "catalog") return { catalog: ["example-model"] };
          return { text: "Finished" };
        },
        async progress() {
          return "";
        },
      },
    };
  });
  await page.goto(new URL("../../build/assistant_ui/manager.html", import.meta.url).href);
  const button = (name) => page.getByRole("button", { name, exact: true });
  const click = (name) => button(name).click();
  await page.getByText(/LOCAL MODELS/).waitFor();
  for (const [width, height] of [
    [1672, 890],
    [1440, 780],
    [1280, 700],
    [1140, 720],
    [1024, 640],
    [900, 620],
    [760, 500],
  ]) {
    await page.setViewportSize({ width, height });
    if (process.env.MANAGER_SCREENSHOTS)
      await page.screenshot({ path: "../build/assistant_ui/manager-" + width + ".png" });
    const issues = await page.evaluate(() =>
      Array.from(
        document.querySelectorAll(
          ".shell,main,aside,.masthead,.dashboard,.panel,.tabs,.card,.cards,.report-actions,.destination,nav,button",
        ),
      )
        .filter(
          (el) =>
            el.clientWidth > 0 &&
            (el.scrollWidth > el.clientWidth + 2 ||
              (el.matches(".cards") &&
                innerHeight >= 700 &&
                el.scrollHeight > el.clientHeight + 3)),
        )
        .map((el) => [
          el.className || el.textContent.slice(0, 28),
          el.scrollWidth - el.clientWidth,
          el.scrollHeight - el.clientHeight,
        ]),
    );
    assert.deepEqual(issues, [], String(width));
  }
  await page.setViewportSize({ width: 1280, height: 720 });
  await click("Check Updates");
  await page.getByText(/npm latest/).waitFor();
  await click("Clear");
  await click("Test local model");
  await page.getByText(/Basic chat/).waitFor();
  await click("Download Model");
  await page.getByRole("textbox", { name: "Ollama model name and tag" }).fill("example:1b");
  await page.keyboard.press("Escape");
  await click("Uninstall");
  await page.keyboard.press("Escape");
  assert.deepEqual(await page.evaluate(() => window.sent), ["diagnostics", "updates", "test"]);
  await click("Set key for OpenAI");
  await page.locator('input[type="password"]').fill("synthetic");
  await click("Save key");
  await button("Manage key for OpenAI").waitFor();
  await click("Manage key for OpenAI");
  await click("Remove key");
  await click("Confirm removal");
  await button("Set key for OpenAI").waitFor();
  await click("Model choices");
  await click("qwen3:8b");
  await click("Cancel");
  await click("Models");
  await page.getByRole("button", { name: "Use model" }).last().click();
  assert.equal(await page.getByLabel("Model", { exact: true }).inputValue(), "qwen3:8b");
  await click("Save provider");
  await page.getByLabel("Provider", { exact: true }).selectOption("OpenAI");
  await click("Discover models");
  await click("Model choices");
  await click("example-model");
  await click("Test Model");
  await click("Run test");
  await page.getByText(/OpenAI · example-model/).waitFor();
  await click("Cancel");
  await click("Agents");
  await page.getByRole("button", { name: "Configure", exact: true }).first().click();
  await page.getByLabel("Effort").selectOption("medium");
  await click("Save provider");
  await click("Settings");
  await page.getByLabel("Privacy mode", { exact: true }).selectOption("Local only");
  await click("Apply privacy");
  assert.equal(await button("Download Model").isDisabled(), true);
  assert.equal(await button("Check Updates").isDisabled(), true);
  await click("Diagnostics");
  await click("Refresh Diagnostics");
  await click("Overview");
  await page.goto(new URL("../../build/assistant_ui/manager.html?environment", import.meta.url).href);
  await click("Key details for OpenAI");
  await page.getByText(/Set OPENAI_API_KEY in the environment/).waitFor();
  assert.equal(await page.locator('input[type="password"]').count(), 0);
  assert.deepEqual(errors, []);
  console.log("Manager dashboard checks passed.");
} finally {
  await browser.close();
}
