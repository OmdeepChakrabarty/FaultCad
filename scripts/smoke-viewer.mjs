import { spawn } from "node:child_process";
import assert from "node:assert/strict";
import { stat } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright";

const rootDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const viewerDir = path.join(rootDir, "apps", "viewer");
const port = 4173;
const baseUrl = `http://127.0.0.1:${port}/`;

const TEMPLATES = [
  {
    machineId: "centrifugal-pump",
    expectedParts: 6,
    faultOriginPartId: "mechanical-seal",
    expectedDownstreamIds: [
      "bearing-housing",
      "drive-shaft",
      "impeller",
      "volute-casing",
    ],
    previewPath: path.join(
      rootDir,
      "templates",
      "centrifugal-pump",
      "dist",
      "preview.png",
    ),
    faultPreviewPath: path.join(
      rootDir,
      "templates",
      "centrifugal-pump",
      "dist",
      "preview-fault.png",
    ),
  },
  {
    machineId: "planetary-gearbox",
    expectedParts: 5,
    faultOriginPartId: "sun-gear",
    expectedDownstreamIds: [
      "planet-gears",
      "planet-carrier",
      "ring-gear",
      "gearbox-housing",
    ],
    previewPath: path.join(
      rootDir,
      "templates",
      "planetary-gearbox",
      "dist",
      "preview.png",
    ),
    faultPreviewPath: path.join(
      rootDir,
      "templates",
      "planetary-gearbox",
      "dist",
      "preview-fault.png",
    ),
  },
];

async function waitForServer(url, timeoutMs = 15000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const res = await fetch(url);
      if (res.ok) return;
    } catch {
      // Server still booting
    }
    await new Promise((r) => setTimeout(r, 250));
  }
  throw new Error(`Timed out waiting for ${url}`);
}

async function run() {
  const preview = spawn(
    "pnpm",
    ["exec", "vite", "preview", "--host", "127.0.0.1", "--port", String(port), "--strictPort"],
    { cwd: viewerDir, stdio: ["ignore", "pipe", "pipe"] },
  );

  let stderrLog = "";
  preview.stderr.on("data", (chunk) => {
    stderrLog += chunk.toString();
  });

  let browser;
  try {
    await waitForServer(baseUrl);

    browser = await chromium.launch({
      headless: true,
      args: [
        "--use-gl=angle",
        "--use-angle=swiftshader",
        "--enable-webgl",
        "--ignore-gpu-blocklist",
      ],
    });

    const page = await browser.newPage({ viewport: { width: 1280, height: 800 } });
    const errors = [];
    const failedRequests = [];

    page.on("pageerror", (err) => errors.push(`pageerror: ${err.message}`));
    page.on("console", (msg) => {
      if (msg.type() === "error") errors.push(`console.error: ${msg.text()}`);
    });
    page.on("response", (res) => {
      if (res.url().includes("/machines/") && res.status() !== 200) {
        failedRequests.push(`${res.status()} ${res.url()}`);
      }
    });

    const results = [];

    for (const spec of TEMPLATES) {
      const targetUrl = `${baseUrl}?machine=${spec.machineId}`;
      await page.goto(targetUrl, { waitUntil: "networkidle" });
      await page.waitForSelector('[data-testid="receipt-badge"]', { timeout: 10000 });
      await page.waitForSelector("canvas", { timeout: 10000 });
      await page.waitForSelector('[data-testid="callout-layer"]', { timeout: 10000 });

      const canvasBox = await page.locator("canvas").boundingBox();
      assert.ok(
        canvasBox && canvasBox.width > 300 && canvasBox.height > 200,
        `${spec.machineId}: Canvas bounding box too small`,
      );

      const badgeText = await page.locator('[data-testid="receipt-badge"]').textContent();
      assert.ok(badgeText?.includes("WATERTIGHT"), `${spec.machineId}: Unexpected badge ${badgeText}`);

      const partCount = await page.locator('[data-testid^="part-card-"]').count();
      assert.equal(partCount, spec.expectedParts, `${spec.machineId}: expected ${spec.expectedParts} parts`);

      const calloutCount = await page.locator('[data-testid^="callout-pin-"]').count();
      assert.ok(calloutCount >= 1, `${spec.machineId}: expected callout pins`);

      // Capture assembled isometric screenshot
      await page.waitForTimeout(300);
      await page.screenshot({ path: spec.previewPath });
      const shotStat = await stat(spec.previewPath);
      assert.ok(shotStat.size > 5000, `${spec.machineId}: screenshot too small`);

      // Set Exploded View to 55% and select root-cause fault origin
      const slider = page.getByLabel("Exploded View");
      await slider.fill("0.55");
      await slider.dispatchEvent("change");
      await page.locator(`[data-testid="part-card-${spec.faultOriginPartId}"]`).click();
      await page.waitForSelector('[data-testid="fault-origin-label"]', { timeout: 5000 });

      for (const downstreamId of spec.expectedDownstreamIds) {
        const item = page.locator(`[data-testid="fault-cascade-item-${downstreamId}"]`);
        assert.equal(
          await item.count(),
          1,
          `${spec.machineId}: expected cascade item for ${downstreamId}`,
        );
      }

      // Capture 55% exploded + fault cascade screenshot
      await page.waitForTimeout(300);
      await page.screenshot({ path: spec.faultPreviewPath });
      const faultStat = await stat(spec.faultPreviewPath);
      assert.ok(faultStat.size > 5000, `${spec.machineId}: fault screenshot too small`);

      // Exercise Cutaway X toggle & Isolate toggle
      await page.locator('[data-testid="cutaway-x-toggle"]').check();
      await page.locator('[data-testid="toggle-isolate"]').click();
      await page.waitForTimeout(150);

      results.push({
        machineId: spec.machineId,
        parts: partCount,
        callouts: calloutCount,
        cascadeHops: spec.expectedDownstreamIds.length,
        previewBytes: shotStat.size,
        faultPreviewBytes: faultStat.size,
        badge: badgeText?.trim(),
      });
    }

    assert.deepEqual(
      failedRequests,
      [],
      `Failed /machines/ requests: ${failedRequests.join(", ")}`,
    );
    assert.deepEqual(errors, [], `Browser errors detected: ${errors.join(" | ")}`);

    console.log(JSON.stringify({ status: "PASS", templates: results }));
  } finally {
    if (browser) await browser.close();
    preview.kill("SIGTERM");
    if (stderrLog.trim() && process.exitCode) {
      console.error(stderrLog);
    }
  }
}

run().catch((err) => {
  console.error(err);
  process.exit(1);
});
