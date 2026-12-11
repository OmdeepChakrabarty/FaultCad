import {
  cpSync,
  existsSync,
  mkdirSync,
  readdirSync,
  readFileSync,
  writeFileSync,
} from "node:fs";
import path from "node:path";
import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react";

const templatesRoot = path.resolve(__dirname, "../../templates");

interface MachineCatalogEntry {
  machineId: string;
  title: string;
}

function listBuiltMachines(): MachineCatalogEntry[] {
  if (!existsSync(templatesRoot)) return [];
  const entries: MachineCatalogEntry[] = [];
  for (const dir of readdirSync(templatesRoot, { withFileTypes: true })) {
    if (!dir.isDirectory()) continue;
    const manifestPath = path.join(templatesRoot, dir.name, "dist", "manifest.json");
    if (!existsSync(manifestPath)) continue;
    try {
      const parsed = JSON.parse(readFileSync(manifestPath, "utf8")) as {
        machineId?: string;
        title?: string;
      };
      entries.push({
        machineId: parsed.machineId ?? dir.name,
        title: parsed.title ?? dir.name,
      });
    } catch {
      // Skip malformed manifest
    }
  }
  return entries.sort((a, b) => a.machineId.localeCompare(b.machineId));
}

/**
 * Serves all built `templates/<id>/dist/` bundles under `/machines/<id>/`
 * during dev and copies them into `dist/machines/` on build so `vite preview`
 * and static hosting work with zero backend.
 */
function faultcadMachinePlugin(): Plugin {
  return {
    name: "faultcad-machine-assets",
    configureServer(server) {
      server.middlewares.use("/machines", (req, res, next) => {
        const rel = (req.url ?? "/").replace(/^\/+/, "").split("?")[0];
        if (rel === "index.json") {
          res.setHeader("Content-Type", "application/json");
          res.end(JSON.stringify(listBuiltMachines()));
          return;
        }
        const [machineId, ...rest] = rel.split("/");
        if (!machineId || rest.length === 0) {
          next();
          return;
        }
        const filePath = path.join(templatesRoot, machineId, "dist", ...rest);
        if (!existsSync(filePath)) {
          next();
          return;
        }
        const ext = path.extname(filePath);
        res.setHeader(
          "Content-Type",
          ext === ".json"
            ? "application/json"
            : ext === ".glb"
              ? "model/gltf-binary"
              : "application/octet-stream",
        );
        res.end(readFileSync(filePath));
      });
    },
    closeBundle() {
      const targetRoot = path.resolve(__dirname, "dist/machines");
      mkdirSync(targetRoot, { recursive: true });
      const catalog = listBuiltMachines();
      writeFileSync(
        path.join(targetRoot, "index.json"),
        JSON.stringify(catalog, null, 2) + "\n",
      );
      for (const entry of catalog) {
        const srcDist = path.join(templatesRoot, entry.machineId, "dist");
        const dstDist = path.join(targetRoot, entry.machineId);
        mkdirSync(dstDist, { recursive: true });
        cpSync(srcDist, dstDist, { recursive: true });
      }
    },
  };
}

export default defineConfig({
  plugins: [react(), faultcadMachinePlugin()],
  build: {
    outDir: "dist",
    emptyOutDir: true,
  },
});
