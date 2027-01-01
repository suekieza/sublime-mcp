import { mkdir, readFile, readdir, writeFile } from "node:fs/promises";

const output = new URL("../build/assistant_ui/", import.meta.url);
const lock = JSON.parse(await readFile(new URL("package-lock.json", import.meta.url), "utf8"));
const notices = ["StudioAssistant desktop UI · third-party notices"];
for (const [path, info] of Object.entries(lock.packages)) {
  if (!path) continue;
  const reviewed = info.dev ? ["MIT", "Apache-2.0"] : ["MIT", "ISC"];
  if (!reviewed.includes(info.license))
    throw new Error("Review license before packaging " + path + " (" + info.license + ")");
  if (info.dev) continue;
  const dir = new URL(path + "/", import.meta.url);
  const names = (await readdir(dir)).filter((file) =>
    /^(licen[cs]e|copying|notice)(\.(txt|md))?$/i.test(file),
  ).sort();
  if (!names.length) throw new Error("Missing license for " + path);
  notices.push(path.slice("node_modules/".length) + " " + info.version);
  for (const file of names)
    notices.push((await readFile(new URL(file, dir), "utf8")).trim());
}
await mkdir(output, { recursive: true });
await writeFile(new URL("THIRD-PARTY-NOTICES.txt", output), notices.join("\n\n") + "\n");
