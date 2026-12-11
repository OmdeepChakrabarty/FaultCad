import { cp, lstat, mkdir, readFile, rm, symlink, writeFile } from "node:fs/promises";
import path from "node:path";

export type AgentTarget = "claude" | "codex" | "opencode" | "antigravity" | "gemini" | "all";

export interface InitAgentAction {
  target: string;
  skillPath: string;
  mode: "native" | "symlink" | "copy";
  mcpConfigPath?: string;
}

export interface InitAgentResult {
  status: "OK";
  sourceSkillDir: string;
  actions: InitAgentAction[];
  mcpSnippet: Record<string, unknown>;
}

const VALID_TARGETS = new Set<string>([
  "claude",
  "codex",
  "opencode",
  "antigravity",
  "gemini",
  "all",
]);

async function linkOrCopySkill(
  repoRoot: string,
  sourceSkillDir: string,
  destSkillDir: string,
): Promise<"symlink" | "copy"> {
  await mkdir(path.dirname(destSkillDir), { recursive: true });
  try {
    const existing = await lstat(destSkillDir);
    if (existing.isSymbolicLink() || existing.isDirectory()) {
      await rm(destSkillDir, { recursive: true, force: true });
    }
  } catch {
    // Destination does not exist yet
  }

  const relSource = path.relative(path.dirname(destSkillDir), sourceSkillDir);
  try {
    await symlink(relSource, destSkillDir, "dir");
    return "symlink";
  } catch {
    await cp(sourceSkillDir, destSkillDir, { recursive: true });
    return "copy";
  }
}

async function mergeJsonFile(
  filePath: string,
  patch: (existing: Record<string, unknown>) => Record<string, unknown>,
): Promise<void> {
  let current: Record<string, unknown> = {};
  try {
    const raw = await readFile(filePath, "utf8");
    current = JSON.parse(raw) as Record<string, unknown>;
  } catch {
    // File does not exist yet
  }
  await mkdir(path.dirname(filePath), { recursive: true });
  const updated = patch(current);
  await writeFile(filePath, JSON.stringify(updated, null, 2) + "\n", "utf8");
}

export async function initAgentSetup(
  targetRaw: string,
  opts: { repoRoot?: string; withMcp?: boolean } = {},
): Promise<InitAgentResult> {
  const target = targetRaw.toLowerCase();
  if (!VALID_TARGETS.has(target)) {
    throw new Error(
      `Invalid agent target "${targetRaw}". Expected one of: claude, codex, opencode, antigravity, gemini, all.`,
    );
  }

  const repoRoot = path.resolve(opts.repoRoot ?? process.cwd());
  const sourceSkillDir = path.join(repoRoot, ".agents", "skills", "faultcad");
  const targets =
    target === "all"
      ? (["claude", "codex", "opencode", "antigravity", "gemini"] as const)
      : ([target] as Array<Exclude<AgentTarget, "all">>);

  const mcpServerEntry = {
    command: "pnpm",
    args: ["faultcad-mcp"],
  };

  const actions: InitAgentAction[] = [];

  for (const t of targets) {
    if (t === "codex" || t === "antigravity") {
      const action: InitAgentAction = {
        target: t,
        skillPath: ".agents/skills/faultcad",
        mode: "native",
      };
      if (opts.withMcp && t === "antigravity") {
        const mcpPath = path.join(repoRoot, ".agents", "mcp_config.json");
        await mergeJsonFile(mcpPath, (cur) => ({
          ...cur,
          mcpServers: {
            ...((cur.mcpServers as Record<string, unknown>) ?? {}),
            faultcad: mcpServerEntry,
          },
        }));
        action.mcpConfigPath = ".agents/mcp_config.json";
      }
      actions.push(action);
      continue;
    }

    if (t === "claude") {
      const dest = path.join(repoRoot, ".claude", "skills", "faultcad");
      const mode = await linkOrCopySkill(repoRoot, sourceSkillDir, dest);
      const action: InitAgentAction = {
        target: "claude",
        skillPath: ".claude/skills/faultcad",
        mode,
      };
      if (opts.withMcp) {
        const mcpPath = path.join(repoRoot, ".mcp.json");
        await mergeJsonFile(mcpPath, (cur) => ({
          ...cur,
          mcpServers: {
            ...((cur.mcpServers as Record<string, unknown>) ?? {}),
            faultcad: mcpServerEntry,
          },
        }));
        action.mcpConfigPath = ".mcp.json";
      }
      actions.push(action);
      continue;
    }

    if (t === "opencode") {
      const dest = path.join(repoRoot, ".opencode", "skill", "faultcad");
      const mode = await linkOrCopySkill(repoRoot, sourceSkillDir, dest);
      const action: InitAgentAction = {
        target: "opencode",
        skillPath: ".opencode/skill/faultcad",
        mode,
      };
      if (opts.withMcp) {
        const ocPath = path.join(repoRoot, "opencode.json");
        await mergeJsonFile(ocPath, (cur) => ({
          ...cur,
          mcp: {
            ...((cur.mcp as Record<string, unknown>) ?? {}),
            faultcad: {
              type: "local",
              command: ["pnpm", "faultcad-mcp"],
              enabled: true,
            },
          },
        }));
        action.mcpConfigPath = "opencode.json";
      }
      actions.push(action);
      continue;
    }

    if (t === "gemini") {
      const dest = path.join(repoRoot, ".gemini", "skills", "faultcad");
      const mode = await linkOrCopySkill(repoRoot, sourceSkillDir, dest);
      actions.push({
        target: "gemini",
        skillPath: ".gemini/skills/faultcad",
        mode,
      });
    }
  }

  return {
    status: "OK",
    sourceSkillDir: ".agents/skills/faultcad",
    actions,
    mcpSnippet: {
      mcpServers: {
        faultcad: mcpServerEntry,
      },
    },
  };
}
