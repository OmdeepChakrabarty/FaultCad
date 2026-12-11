import { useCallback, useEffect, useState } from "react";
import { Canvas } from "@react-three/fiber";
import type { AssemblyManifest } from "@faultcad/ir";
import {
  CalloutOverlay,
  CalloutProjector,
  type ProjectedSceneState,
} from "./scene/CalloutPins.js";
import { IsometricRig, type CameraPreset } from "./scene/IsometricRig.js";
import { MachineModel, type CutawayState } from "./scene/MachineModel.js";
import { FAULT_COLORS, useFaultCascade } from "./state/useFaultStore.js";
import { FaultInspector } from "./ui/FaultInspector.js";

interface MachineCatalogEntry {
  machineId: string;
  title: string;
}

const INITIAL_CUTAWAY: CutawayState = {
  xEnabled: false,
  yEnabled: false,
  zEnabled: false,
  xRatio: 0.5,
  yRatio: 0.55,
  zRatio: 0.5,
  housingOnly: true,
};

const EMPTY_SCENE_STATE: ProjectedSceneState = {
  pins: [],
  modelBox: { minX: 0, maxX: 0, minY: 0, maxY: 0 },
  viewport: { width: 0, height: 0 },
};

function getInitialMachineId(): string {
  const params = new URLSearchParams(window.location.search);
  return params.get("machine") || "centrifugal-pump";
}

export function App() {
  const [catalog, setCatalog] = useState<MachineCatalogEntry[]>([]);
  const [machineId, setMachineId] = useState<string>(getInitialMachineId);
  const [manifest, setManifest] = useState<AssemblyManifest | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [selectedPartId, setSelectedPartId] = useState<string | null>(null);
  const [isolated, setIsolated] = useState<boolean>(false);
  const [showCallouts, setShowCallouts] = useState<boolean>(true);
  const [sceneState, setSceneState] =
    useState<ProjectedSceneState>(EMPTY_SCENE_STATE);
  const [explodeFactor, setExplodeFactor] = useState<number>(0);
  const [cutaway, setCutaway] = useState<CutawayState>(INITIAL_CUTAWAY);
  const [preset, setPreset] = useState<CameraPreset>("iso");
  const [presetTrigger, setPresetTrigger] = useState<number>(0);

  useEffect(() => {
    fetch("/machines/index.json")
      .then((res) => (res.ok ? (res.json() as Promise<MachineCatalogEntry[]>) : []))
      .then(setCatalog)
      .catch(() => {
        // Optional index fallback
      });
  }, []);

  useEffect(() => {
    let cancelled = false;
    setError(null);
    setSelectedPartId(null);
    setIsolated(false);
    setExplodeFactor(0);
    setSceneState(EMPTY_SCENE_STATE);

    fetch(`/machines/${machineId}/manifest.json`)
      .then((res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return res.json() as Promise<AssemblyManifest>;
      })
      .then((data) => {
        if (!cancelled) setManifest(data);
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : String(err));
        }
      });

    return () => {
      cancelled = true;
    };
  }, [machineId]);

  const handleMachineChange = (nextId: string) => {
    setMachineId(nextId);
    const url = new URL(window.location.href);
    url.searchParams.set("machine", nextId);
    window.history.replaceState({}, "", url);
  };

  const handleSceneUpdate = useCallback((next: ProjectedSceneState) => {
    setSceneState(next);
  }, []);

  const cascade = useFaultCascade(manifest, selectedPartId);

  if (error) {
    return (
      <div style={{ padding: 24 }}>
        Failed to load manifest for "{machineId}": {error}
      </div>
    );
  }

  if (!manifest) {
    return <div style={{ padding: 24 }}>Loading FaultCAD machine...</div>;
  }

  const selectedPart =
    manifest.parts.find((p) => p.partId === selectedPartId) ?? null;

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="topbar-title">
          <span className="brand-tag">FAULTCAD</span>
          <select
            aria-label="Select Machine Template"
            data-testid="machine-selector"
            className="machine-select"
            value={machineId}
            onChange={(e) => handleMachineChange(e.target.value)}
          >
            {(catalog.length > 0
              ? catalog
              : [
                  { machineId: "centrifugal-pump", title: "Single-Stage Centrifugal Pump" },
                  { machineId: "planetary-gearbox", title: "Epicyclic Planetary Gearbox" },
                ]
            ).map((item) => (
              <option key={item.machineId} value={item.machineId}>
                {item.title}
              </option>
            ))}
          </select>
          <span className="badge" data-testid="receipt-badge">
            {manifest.verificationReceipt.watertight ? "WATERTIGHT" : "OPEN"} |{" "}
            {manifest.verificationReceipt.irHash}
          </span>
        </div>

        <div className="controls-bar">
          <button
            type="button"
            data-testid="toggle-callouts"
            className={`btn ${showCallouts ? "btn-active" : ""}`}
            onClick={() => setShowCallouts((v) => !v)}
          >
            CALLOUTS
          </button>
          <button
            type="button"
            data-testid="toggle-isolate"
            className={`btn ${isolated ? "btn-active" : ""}`}
            disabled={!selectedPartId}
            onClick={() => setIsolated((v) => !v)}
          >
            ISOLATE
          </button>
          <span style={{ width: 6 }} />
          {(["iso", "front", "side", "top"] as const).map((view) => (
            <button
              key={view}
              type="button"
              className={`btn ${preset === view ? "btn-active" : ""}`}
              onClick={() => {
                setPreset(view);
                setPresetTrigger((n) => n + 1);
              }}
            >
              {view.toUpperCase()}
            </button>
          ))}
        </div>
      </header>

      <main className="viewport">
        <Canvas
          orthographic
          dpr={[1, 2]}
          gl={{
            antialias: true,
            powerPreference: "low-power",
            localClippingEnabled: true,
            preserveDrawingBuffer: true,
          }}
          onPointerMissed={() => setSelectedPartId(null)}
        >
          <hemisphereLight args={["#ffffff", "#ded9ce", 0.95]} />
          <ambientLight intensity={0.85} />
          <directionalLight position={[140, 200, 150]} intensity={1.15} />
          <directionalLight position={[-120, -40, -110]} intensity={0.5} />
          <IsometricRig
            boundingBox={manifest.boundingBox}
            preset={preset}
            presetTrigger={presetTrigger}
          />
          <MachineModel
            machineId={machineId}
            manifest={manifest}
            selectedPartId={selectedPartId}
            isolated={isolated}
            faultRoles={cascade.roles}
            onSelectPart={setSelectedPartId}
            explodeFactor={explodeFactor}
            cutaway={cutaway}
          />
          <CalloutProjector
            parts={manifest.parts}
            boundingBox={manifest.boundingBox}
            explodeFactor={explodeFactor}
            enabled={showCallouts}
            onUpdate={handleSceneUpdate}
          />
        </Canvas>
        {showCallouts && (
          <CalloutOverlay
            sceneState={sceneState}
            selectedPartId={selectedPartId}
            isolated={isolated}
            faultRoles={cascade.roles}
            onSelectPart={(id) =>
              setSelectedPartId((prev) => (prev === id ? null : id))
            }
          />
        )}
      </main>

      <aside className="sidebar">
        <div className="panel-card">
          <div className="section-label">
            Exploded View ({Math.round(explodeFactor * 100)}%)
          </div>
          <input
            aria-label="Exploded View"
            className="nb-range"
            type="range"
            min={0}
            max={1}
            step={0.01}
            value={explodeFactor}
            onChange={(e) => setExplodeFactor(Number(e.target.value))}
            style={{ width: "100%" }}
          />
        </div>

        <div className="cutaway-box">
          <div className="cutaway-header">
            <span className="section-label" style={{ marginBottom: 0 }}>
              Cutaway Planes
            </span>
            <label className="cutaway-scope">
              <input
                type="checkbox"
                className="nb-check"
                checked={cutaway.housingOnly}
                onChange={(e) =>
                  setCutaway((c) => ({ ...c, housingOnly: e.target.checked }))
                }
              />
              Housing only
            </label>
          </div>
          {(
            [
              { axis: "X", enKey: "xEnabled", valKey: "xRatio" },
              { axis: "Y", enKey: "yEnabled", valKey: "yRatio" },
              { axis: "Z", enKey: "zEnabled", valKey: "zRatio" },
            ] as const
          ).map(({ axis, enKey, valKey }) => (
            <div key={axis} className="cutaway-row">
              <label className="cutaway-check">
                <input
                  type="checkbox"
                  className="nb-check"
                  data-testid={`cutaway-${axis.toLowerCase()}-toggle`}
                  checked={cutaway[enKey]}
                  onChange={(e) =>
                    setCutaway((c) => ({ ...c, [enKey]: e.target.checked }))
                  }
                />
                {axis}
              </label>
              <input
                aria-label={`Cutaway ${axis}`}
                className="nb-range"
                type="range"
                min={0.05}
                max={0.95}
                step={0.01}
                disabled={!cutaway[enKey]}
                value={cutaway[valKey]}
                onChange={(e) =>
                  setCutaway((c) => ({ ...c, [valKey]: Number(e.target.value) }))
                }
                style={{ flex: 1 }}
              />
            </div>
          ))}
        </div>

        <FaultInspector
          manifest={manifest}
          selectedPartId={selectedPartId}
          cascade={cascade}
          onSelectOrigin={setSelectedPartId}
        />

        {selectedPart && (
          <div className="selected-card">
            <div className="section-label">Selected Component</div>
            <div style={{ fontWeight: 700, fontSize: 13 }}>
              {selectedPart.callout.label}
            </div>
            <div style={{ fontSize: 12, marginTop: 4 }}>
              {selectedPart.callout.summary}
            </div>
            {selectedPart.callout.nominalSpec && (
              <div
                className="mono"
                style={{ fontSize: 11, fontWeight: 600, marginTop: 6 }}
              >
                {selectedPart.callout.nominalSpec}
              </div>
            )}
          </div>
        )}

        <div>
          <div className="section-label">Parts ({manifest.parts.length})</div>
          <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
            {manifest.parts.map((part) => {
              const selected = part.partId === selectedPartId;
              const role = cascade.roles.get(part.partId);
              const swatchColor =
                role && role !== "unaffected"
                  ? FAULT_COLORS[role]
                  : (part.colorHex ?? "#6c93b5");
              return (
                <div
                  key={part.partId}
                  data-testid={`part-card-${part.partId}`}
                  className={`part-card ${selected ? "selected" : ""}`}
                  onClick={() => setSelectedPartId(selected ? null : part.partId)}
                >
                  <div className="part-header">
                    <span>
                      <span
                        className="swatch"
                        style={{ backgroundColor: swatchColor }}
                      />
                      {part.callout.label}
                    </span>
                    <span
                      className="mono"
                      style={{ fontSize: 10, fontWeight: 700 }}
                    >
                      {role && role !== "unaffected"
                        ? role.toUpperCase()
                        : part.subsystem.toUpperCase()}
                    </span>
                  </div>
                  <div className="part-meta">
                    {part.callout.nominalSpec ?? part.partId}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </aside>
    </div>
  );
}
