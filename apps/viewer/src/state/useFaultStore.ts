import { useMemo } from "react";
import type { AssemblyManifest, IRFaultEdge } from "@faultcad/ir";

export type FaultRole = "origin" | "depth-1" | "depth-2+" | "unaffected";

export interface FaultCascadeStep {
  edge: IRFaultEdge;
  depth: number;
}

export interface FaultCascadeResult {
  originId: string | null;
  roles: Map<string, FaultRole>;
  depths: Map<string, number>;
  steps: FaultCascadeStep[];
}

export const FAULT_COLORS: Record<FaultRole, string> = {
  origin: "#FF3B30",
  "depth-1": "#FF9F1C",
  "depth-2+": "#FFE500",
  unaffected: "#94A3B8",
};

/**
 * Computes downstream cascading fault impact from `originId` using BFS
 * over `manifest.faultGraph.edges`. Pure client-side logic, zero runtime LLM calls.
 */
export function computeFaultCascade(
  manifest: AssemblyManifest | null,
  originId: string | null,
): FaultCascadeResult {
  const roles = new Map<string, FaultRole>();
  const depths = new Map<string, number>();
  const steps: FaultCascadeStep[] = [];

  if (!manifest || !originId) {
    return { originId: null, roles, depths, steps };
  }

  const adj = new Map<string, IRFaultEdge[]>();
  for (const part of manifest.parts) {
    adj.set(part.partId, []);
    roles.set(part.partId, "unaffected");
  }
  for (const edge of manifest.faultGraph.edges) {
    const list = adj.get(edge.fromPartId);
    if (list) list.push(edge);
  }

  const queue: Array<{ partId: string; depth: number }> = [
    { partId: originId, depth: 0 },
  ];
  depths.set(originId, 0);
  roles.set(originId, "origin");

  while (queue.length > 0) {
    const { partId, depth } = queue.shift()!;
    const outgoing = adj.get(partId) ?? [];
    for (const edge of outgoing) {
      const nextDepth = depth + 1;
      steps.push({ edge, depth: nextDepth });
      if (!depths.has(edge.toPartId)) {
        depths.set(edge.toPartId, nextDepth);
        roles.set(edge.toPartId, nextDepth === 1 ? "depth-1" : "depth-2+");
        queue.push({ partId: edge.toPartId, depth: nextDepth });
      }
    }
  }

  return { originId, roles, depths, steps };
}

export function useFaultCascade(
  manifest: AssemblyManifest | null,
  originId: string | null,
): FaultCascadeResult {
  return useMemo(
    () => computeFaultCascade(manifest, originId),
    [manifest, originId],
  );
}
