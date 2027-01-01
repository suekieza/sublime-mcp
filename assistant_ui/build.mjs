import { build } from "esbuild";
import "./notices.mjs";
import { createHash } from "node:crypto";
import { mkdir, readFile, writeFile } from "node:fs/promises";

const output = new URL("../build/assistant_ui/", import.meta.url);
await mkdir(output, { recursive: true });
const base = await readFile("src/base.css", "utf8");

for (const [name, entry, stylesheet] of [
  ["assistant", "src/Assistant.tsx", "src/assistant.css"],
  ["demo", "demo/Demo.tsx", "demo/sample.css"],
  ["manager", "manager/Manager.tsx", "manager/manager.css"],
  ["merge", "merge/Merge.tsx", "merge/merge.css"],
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
  const title = name === "manager" ? "Assistant Manager" :
    name === "merge" ? "Merge Assistant" : "Text Assistant";
  const page = new URL(name + ".html", output);
  // Only the exact bundled script may run inline.
  const code = script.text.replace(/<\/script/gi, "<\\/script");
  const hash = createHash("sha256").update(code).digest("base64");
  await writeFile(
    page,
    `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'sha256-${hash}'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<title>${title}${name === "demo" ? " · Offline preview" : ""}</title>
<style>${css}</style>
</head>
<body><div id="root"></div>
<script>${code}</script>
</body></html>`,
  );
  console.log(page.pathname);
}
