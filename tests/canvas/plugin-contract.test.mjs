import assert from "node:assert/strict";
import { access, readFile } from "node:fs/promises";
import test from "node:test";

const rootUrl = new URL("../../", import.meta.url);

test("plugin exports the Threadlight lifecycle extension", async () => {
  const plugin = JSON.parse(
    await readFile(new URL("plugin.json", rootUrl), "utf8"),
  );

  assert.equal(plugin.extensions, ".github/extensions/");
  await access(
    new URL(
      ".github/extensions/threadlight-lifecycle/extension.mjs",
      rootUrl,
    ),
  );
});

test("threadlight-auto opens the Lifecycle Canvas at bootstrap by its registered id", async () => {
  const provider = await readFile(
    new URL(".github/extensions/threadlight-lifecycle/lib/canvas-provider.mjs", rootUrl),
    "utf8",
  );
  const id = /createCanvas\(\{\s*id: "([^"]+)"/.exec(provider)?.[1];
  assert.equal(id, "threadlight-lifecycle");
  const skill = (
    await readFile(new URL("skills/threadlight-auto/SKILL.md", rootUrl), "utf8")
  ).replace(/\s+/g, " ");
  const section = skill.slice(skill.indexOf("## Open the Lifecycle Canvas"));
  assert.ok(section.length > 0 && skill.includes("## Open the Lifecycle Canvas"), "bootstrap section present");
  for (const marker of [
    `\`open_canvas\` with \`canvasId: "${id}"\``,
    "before the first `--run`",
    "keep going in chat",
    "Open the demo",
  ]) {
    assert.ok(section.includes(marker), marker);
  }
});
