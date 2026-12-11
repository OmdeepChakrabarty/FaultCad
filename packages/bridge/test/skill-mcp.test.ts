import { describe, it } from "node:test";
import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { cp, mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { MCP_TOOLS, initAgentSetup } from "../src/index.js";

function estimateTokens(text: string): number {
  // Conservative GPT/Claude/Gemini token estimate (~3.6 chars/token for mixed prose + JSON/code)
  return Math.ceil(text.length / 3.6);
}

describe("Skill token budget, MCP schema, and init-agent", () => {
  it("keeps SKILL.md + MCP_TOOLS strictly under 1,500 tokens and vendor-agnostic", async () => {
    const repoRoot = path.resolve(process.cwd(), "../..");
    const skillPath = path.join(repoRoot, ".agents", "skills", "faultcad", "SKILL.md");
    const skillText = await readFile(skillPath, "utf8");

    const lines = skillText.split(/\r?\n/).length;
    const bytes = Buffer.byteLength(skillText, "utf8");
    assert.ok(lines < 300, `SKILL.md has ${lines} lines (>= 300)`);
    assert.ok(bytes < 12 * 1024, `SKILL.md is ${bytes} bytes (>= 12 KB)`);

    // Must contain zero vendor-specific slash commands, hooks, or subagent assumptions
    assert.equal(/\/(plan|browser|swarm)|hooks\.json|subagent/i.test(skillText), false);

    // Must contain inline Sculta-Pipe primer
    assert.ok(skillText.includes('units("mm")'));
    assert.ok(skillText.includes("bevel("));

    assert.equal(MCP_TOOLS.length, 4);
    assert.deepEqual(
      MCP_TOOLS.map((t) => t.name),
      ["fc_build", "fc_verify", "fc_manifest", "fc_export"],
    );

    const mcpJson = JSON.stringify(MCP_TOOLS);
    const skillTokens = estimateTokens(skillText);
    const mcpTokens = estimateTokens(mcpJson);
    const totalTokens = skillTokens + mcpTokens;

    assert.ok(
      totalTokens < 1500,
      `Combined token budget exceeded: ${totalTokens} (skill=${skillTokens}, mcp=${mcpTokens})`,
    );
  });

  it("initAgentSetup wires skills and non-destructive MCP configs across targets", async () => {
    const repoRoot = path.resolve(process.cwd(), "../..");
    const tmpRepo = await mkdtemp(path.join(os.tmpdir(), "faultcad-init-"));
    const skillSrc = path.join(repoRoot, ".agents", "skills", "faultcad");
    const tmpSkill = path.join(tmpRepo, ".agents", "skills", "faultcad");
    await mkdir(path.dirname(tmpSkill), { recursive: true });
    await cp(skillSrc, tmpSkill, { recursive: true });

    try {
      const res = await initAgentSetup("all", { repoRoot: tmpRepo, withMcp: true });
      assert.equal(res.status, "OK");
      assert.equal(res.actions.length, 5);

      const claudeMcp = JSON.parse(
        await readFile(path.join(tmpRepo, ".mcp.json"), "utf8"),
      );
      assert.equal(claudeMcp.mcpServers.faultcad.command, "pnpm");
      assert.deepEqual(claudeMcp.mcpServers.faultcad.args, ["faultcad-mcp"]);

      const agyMcp = JSON.parse(
        await readFile(path.join(tmpRepo, ".agents", "mcp_config.json"), "utf8"),
      );
      assert.equal(agyMcp.mcpServers.faultcad.command, "pnpm");
    } finally {
      await rm(tmpRepo, { recursive: true, force: true });
    }
  });

  it("faultcad-mcp responds to initialize and tools/list over stdio", async () => {
    const mcpEntry = path.resolve(process.cwd(), "dist/src/mcp-server.js");
    const child = spawn("node", [mcpEntry], { stdio: ["pipe", "pipe", "pipe"] });

    const lines: string[] = [];
    child.stdout.on("data", (chunk) => {
      for (const l of chunk.toString().split("\n")) {
        if (l.trim()) lines.push(l.trim());
      }
    });

    child.stdin.write(
      JSON.stringify({ jsonrpc: "2.0", id: 1, method: "initialize", params: {} }) + "\n",
    );
    child.stdin.write(
      JSON.stringify({ jsonrpc: "2.0", id: 2, method: "tools/list", params: {} }) + "\n",
    );
    child.stdin.end();

    await new Promise<void>((resolve) => child.on("close", () => resolve()));

    assert.equal(lines.length, 2);
    const initResp = JSON.parse(lines[0]);
    assert.equal(initResp.result.serverInfo.name, "faultcad-mcp");
    const toolsResp = JSON.parse(lines[1]);
    assert.equal(toolsResp.result.tools.length, 4);
  });
});
