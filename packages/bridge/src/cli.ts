#!/usr/bin/env node
import { buildMachine, exportMachine, manifestMachine } from "./builder.js";
import { verifyMachine } from "./gate.js";
import { initAgentSetup } from "./init-agent.js";

interface ParsedArgs {
  command: string | undefined;
  projectDir: string | undefined;
  json: boolean;
  withMcp: boolean;
  outDir: string | undefined;
  parts: string[] | undefined;
  retriesUsed: number;
}

function parseCliArgs(argv: string[]): ParsedArgs {
  const positional: string[] = [];
  let json = false;
  let withMcp = false;
  let outDir: string | undefined;
  let parts: string[] | undefined;
  let retriesUsed = 0;

  for (let i = 0; i < argv.length; i++) {
    const arg = argv[i];
    if (arg === "--json") {
      json = true;
    } else if (arg === "--mcp") {
      withMcp = true;
    } else if (arg === "--out" && i + 1 < argv.length) {
      outDir = argv[++i];
    } else if (arg === "--parts" && i + 1 < argv.length) {
      parts = argv[++i]
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
    } else if (arg === "--retries-used" && i + 1 < argv.length) {
      retriesUsed = Number(argv[++i]) || 0;
    } else if (arg.startsWith("-")) {
      throw new CliUsageError(`Unknown or incomplete flag: ${arg}`);
    } else {
      positional.push(arg);
    }
  }

  return {
    command: positional[0],
    projectDir: positional[1],
    json,
    withMcp,
    outDir,
    parts,
    retriesUsed,
  };
}

class CliUsageError extends Error {}

function printUsage(): void {
  console.error(
    "Usage: faultcad <build|verify|manifest|export|init-agent> <target> [--json] [--mcp] [--out <dir>] [--parts a,b] [--retries-used n]",
  );
}

async function main(): Promise<void> {
  const args = parseCliArgs(process.argv.slice(2));
  if (!args.command || !args.projectDir) {
    printUsage();
    process.exitCode = 2;
    return;
  }

  if (args.command === "build") {
    const result = await buildMachine(args.projectDir, { partFilter: args.parts });
    if (args.json) {
      console.log(JSON.stringify({ status: "OK", command: "build", ...result }));
    } else {
      console.log(
        `Built ${result.machineId} (${result.parts.length} parts, irHash=${result.irHash})`,
      );
    }
    return;
  }

  if (args.command === "verify") {
    const report = await verifyMachine(args.projectDir, {
      retriesUsed: args.retriesUsed,
    });
    if (args.json) {
      console.log(JSON.stringify(report));
    } else if (report.status === "PASS") {
      console.log(
        `Verified PASS (irHash=${report.irHash}, minClearance=${report.summary.minClearanceMm}mm)`,
      );
    } else {
      console.error(
        `Verified FAIL (${report.failures.length} issue(s)): ${report.failures.map((f) => f.suggestedFix).join("; ")}`,
      );
    }
    if (report.status === "FAIL") {
      process.exitCode = 1;
    }
    return;
  }

  if (args.command === "manifest") {
    const result = await manifestMachine(args.projectDir, { outDir: args.outDir });
    if (args.json) {
      console.log(
        JSON.stringify({
          status: "OK",
          command: "manifest",
          manifestPath: result.manifestPath,
          irHash: result.manifest.verificationReceipt.irHash,
        }),
      );
    } else {
      console.log(`Wrote manifest: ${result.manifestPath}`);
    }
    return;
  }

  if (args.command === "export") {
    const result = await exportMachine(args.projectDir, {
      outDir: args.outDir,
      partFilter: args.parts,
    });
    if (args.json) {
      console.log(JSON.stringify({ status: "OK", command: "export", ...result }));
    } else {
      console.log(
        `Exported ${result.machineId} -> ${result.glbPath} (${result.glbBytes} bytes)`,
      );
    }
    return;
  }

  if (args.command === "init-agent") {
    const result = await initAgentSetup(args.projectDir, {
      withMcp: args.withMcp,
    });
    if (args.json) {
      console.log(JSON.stringify(result));
    } else {
      for (const act of result.actions) {
        console.log(
          `${act.target}: ${act.skillPath} (${act.mode})${act.mcpConfigPath ? ` + ${act.mcpConfigPath}` : ""}`,
        );
      }
    }
    return;
  }

  throw new CliUsageError(`Unknown command: ${args.command}`);
}

main().catch((err: unknown) => {
  const message = err instanceof Error ? err.message : String(err);
  const wantsJson = process.argv.includes("--json");
  if (wantsJson) {
    console.log(JSON.stringify({ status: "ERROR", error: message }));
  } else {
    console.error(`Error: ${message}`);
  }
  process.exitCode = err instanceof CliUsageError ? 2 : 1;
});
