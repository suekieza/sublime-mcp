import { build } from "esbuild";
import { mkdir, readFile, writeFile } from "node:fs/promises";

const output = new URL("../build/assistant_ui/", import.meta.url);
await mkdir(output, { recursive: true });
const base = await readFile("src/base.css", "utf8");

for (const [name, entry, stylesheet] of [
  ["assistant", "src/Assistant.tsx", "src/assistant.css"],
  ["demo", "demo/Demo.tsx", "demo/sample.css"],
  ["manager", "manager/Manager.tsx", "manager/manager.css"],
]) {
  const {
    outputFiles: [script],
  } = await build({
    entryPoints: [entry],
    bundle: true,
    minify: true,
    target: "es2022",
    write: false,
    legalComments: "inline",
    define: { "process.env.NODE_ENV": '"production"' },
  });
  const css = (name === "manager" ? "" : base) + (await readFile(stylesheet, "utf8"));
  const title = name === "manager" ? "Assistant Manager" : "Sublime MCP Assistant";
  const page = new URL(name + ".html", output);
  await writeFile(
    page,
    `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>${title}${name === "demo" ? " · Offline preview" : ""}</title>
<style>${css}</style>
</head>
<body><div id="root"></div>
<script>${script.text.replace(/<\/script/gi, "<\\/script")}</script>
</body></html>`,
  );
  console.log(page.pathname);
}
