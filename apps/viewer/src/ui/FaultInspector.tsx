import type { AssemblyManifest } from "@faultcad/ir";
import type { FaultCascadeResult } from "../state/useFaultStore.js";

interface FaultInspectorProps {
  manifest: AssemblyManifest;
  selectedPartId: string | null;
  cascade: FaultCascadeResult;
  onSelectOrigin: (partId: string | null) => void;
}

export function FaultInspector({
  manifest,
  selectedPartId,
  cascade,
  onSelectOrigin,
}: FaultInspectorProps) {
  const partMap = new Map(manifest.parts.map((p) => [p.partId, p]));
  const selectedPart = selectedPartId ? partMap.get(selectedPartId) : null;

  // Unique root-cause candidates (parts with outgoing fault edges)
  const faultSources = Array.from(
    new Set(manifest.faultGraph.edges.map((e) => e.fromPartId)),
  );

  return (
    <div className="fault-box" data-testid="fault-inspector">
      <div className="cutaway-header">
        <span className="section-label" style={{ marginBottom: 0 }}>
          Fault Propagation
        </span>
        {cascade.originId && (
          <button
            type="button"
            className="btn"
            style={{ padding: "2px 6px", fontSize: 11 }}
            onClick={() => onSelectOrigin(null)}
          >
            Clear
          </button>
        )}
      </div>

      {!cascade.originId ? (
        <div style={{ fontSize: 12, color: "#475569" }}>
          Click a part to simulate failure cascade, or pick a fault origin:
          <div style={{ display: "flex", flexWrap: "wrap", gap: 4, marginTop: 6 }}>
            {faultSources.map((id) => (
              <button
                key={id}
                type="button"
                data-testid={`fault-origin-${id}`}
                className="btn"
                style={{ fontSize: 11, padding: "2px 6px" }}
                onClick={() => onSelectOrigin(id)}
              >
                {partMap.get(id)?.callout.label ?? id}
              </button>
            ))}
          </div>
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
          <div className="fault-legend">
            <span className="legend-dot" style={{ background: "#dc2626" }} /> Origin
            <span className="legend-dot" style={{ background: "#d97706" }} /> 1-Hop
            <span className="legend-dot" style={{ background: "#eab308" }} /> 2+ Hop
          </div>

          <div style={{ fontSize: 12 }}>
            <strong>Origin:</strong>{" "}
            <span data-testid="fault-origin-label">
              {selectedPart?.callout.label ?? cascade.originId}
            </span>
          </div>

          {cascade.steps.length === 0 ? (
            <div style={{ fontSize: 11, color: "#64748b" }}>
              Terminal component (no downstream fault edges).
            </div>
          ) : (
            cascade.steps.map(({ edge, depth }) => {
              const fromLabel = partMap.get(edge.fromPartId)?.callout.label ?? edge.fromPartId;
              const toLabel = partMap.get(edge.toPartId)?.callout.label ?? edge.toPartId;
              return (
                <div
                  key={`${edge.fromPartId}-${edge.toPartId}-${edge.faultMode}`}
                  data-testid={`fault-cascade-item-${edge.toPartId}`}
                  className={`fault-step depth-${depth === 1 ? "1" : "2"}`}
                  onClick={() => onSelectOrigin(edge.toPartId)}
                >
                  <div className="fault-step-head">
                    <span>
                      H{depth}: {fromLabel} &rarr; {toLabel}
                    </span>
                    <span className={`sev-pill sev-${edge.severity}`}>
                      {edge.severity}
                    </span>
                  </div>
                  <div className="mono" style={{ fontSize: 10, color: "#475569" }}>
                    {edge.faultMode}
                  </div>
                  {edge.mechanism && (
                    <div style={{ fontSize: 11, marginTop: 2 }}>{edge.mechanism}</div>
                  )}
                  <div style={{ fontSize: 11, color: "#991b1b", marginTop: 2 }}>
                    Symptom: {edge.symptom}
                  </div>
                </div>
              );
            })
          )}
        </div>
      )}
    </div>
  );
}
