#!/usr/bin/env node
import readline from "node:readline";
import { buildMachine, exportMachine, manifestMachine } from "./builder.js";
import { verifyMachine } from "./gate.js";

export interface McpToolDefinition {
  name: string;
  description: string;
  inputSchema: {
    type: "object";
    properties: Record<string, unknown>;
    required: string[];
  };
}

export const MCP_TOOLS: McpToolDefinition[] = [
  {
    name: "fc_build",
    description: "Compile Sculta parts in mm and return watertight/wall stats.",
    inputSchema: {
      type: "object",
      properties: {
        projectDir: { type: "string" },
        partIds: { type: "array", items: { type: "string" } },
      },
      required: ["projectDir"],
    },
  },
  {
    name: "fc_verify",
    description: "Run deterministic manifold, bounds, wall, BVH clearance, and DAG checks.",
    inputSchema: {
      type: "object",
      properties: {
        projectDir: { type: "string" },
        retriesUsed: { type: "number" },
      },
      required: ["projectDir"],
    },
  },
  {
    name: "fc_manifest",
    description: "Validate IR and write dist/manifest.json with verification receipt.",
    inputSchema: {
      type: "object",
      properties: {
        projectDir: { type: "string" },
        outDir: { type: "string" },
      },
      required: ["projectDir"],
    },
  },
  {
    name: "fc_export",
    description: "Pack verified parts into dist/model.glb and dist/manifest.json.",
    inputSchema: {
      type: "object",
      properties: {
        projectDir: { type: "string" },
        outDir: { type: "string" },
        partIds: { type: "array", items: { type: "string" } },
      },
      required: ["projectDir"],
    },
  },
];

interface JsonRpcRequest {
  jsonrpc?: string;
  id?: string | number | null;
  method: string;
  params?: Record<string, unknown>;
}

function sendResponse(msg: Record<string, unknown>): void {
  process.stdout.write(JSON.stringify({ jsonrpc: "2.0", ...msg }) + "\n");
}

async function handleToolCall(
  name: string,
  args: Record<string, unknown>,
): Promise<{ content: Array<{ type: "text"; text: string }>; isError?: boolean }> {
  const projectDir = String(args.projectDir ?? "");
  const outDir = typeof args.outDir === "string" ? args.outDir : undefined;
  const partFilter = Array.isArray(args.partIds)
    ? args.partIds.map(String)
    : undefined;
  const retriesUsed =
    typeof args.retriesUsed === "number" ? args.retriesUsed : 0;

  try {
    if (name === "fc_build") {
      const res = await buildMachine(projectDir, { partFilter });
      return { content: [{ type: "text", text: JSON.stringify(res) }] };
    }
    if (name === "fc_verify") {
      const report = await verifyMachine(projectDir, { retriesUsed });
      return {
        content: [{ type: "text", text: JSON.stringify(report) }],
        isError: report.status === "FAIL",
      };
    }
    if (name === "fc_manifest") {
      const res = await manifestMachine(projectDir, { outDir });
      return {
        content: [
          {
            type: "text",
            text: JSON.stringify({
              status: "OK",
              manifestPath: res.manifestPath,
              irHash: res.manifest.verificationReceipt.irHash,
            }),
          },
        ],
      };
    }
    if (name === "fc_export") {
      const res = await exportMachine(projectDir, { outDir, partFilter });
      return { content: [{ type: "text", text: JSON.stringify(res) }] };
    }
    return {
      content: [{ type: "text", text: JSON.stringify({ error: `Unknown tool: ${name}` }) }],
      isError: true,
    };
  } catch (err: unknown) {
    const message = err instanceof Error ? err.message : String(err);
    return {
      content: [{ type: "text", text: JSON.stringify({ status: "ERROR", error: message }) }],
      isError: true,
    };
  }
}

export function startMcpServer(): void {
  const rl = readline.createInterface({
    input: process.stdin,
    crlfDelay: Infinity,
  });

  rl.on("line", async (line) => {
    const trimmed = line.trim();
    if (!trimmed) return;

    let req: JsonRpcRequest;
    try {
      req = JSON.parse(trimmed) as JsonRpcRequest;
    } catch {
      sendResponse({
        id: null,
        error: { code: -32700, message: "Parse error" },
      });
      return;
    }

    if (req.id === undefined || req.id === null) {
      // Notification (e.g. notifications/initialized) requires no response.
      return;
    }

    if (req.method === "initialize") {
      sendResponse({
        id: req.id,
        result: {
          protocolVersion: "2024-11-05",
          capabilities: { tools: {} },
          serverInfo: { name: "faultcad-mcp", version: "0.1.0" },
        },
      });
      return;
    }

    if (req.method === "ping") {
      sendResponse({ id: req.id, result: {} });
      return;
    }

    if (req.method === "tools/list") {
      sendResponse({ id: req.id, result: { tools: MCP_TOOLS } });
      return;
    }

    if (req.method === "tools/call") {
      const params = req.params ?? {};
      const toolName = String(params.name ?? "");
      const toolArgs =
        typeof params.arguments === "object" && params.arguments !== null
          ? (params.arguments as Record<string, unknown>)
          : {};
      const result = await handleToolCall(toolName, toolArgs);
      sendResponse({ id: req.id, result });
      return;
    }

    sendResponse({
      id: req.id,
      error: { code: -32601, message: `Method not found: ${req.method}` },
    });
  });
}

// Run stdio server only when executed directly as CLI entry point.
const isDirectEntry =
  process.argv[1]?.endsWith("mcp-server.js") ||
  process.argv[1]?.endsWith("faultcad-mcp");
if (isDirectEntry) {
  startMcpServer();
}
