import { z } from "zod";

export const Vec3Schema = z.tuple([z.number(), z.number(), z.number()]);

export const PartIdSchema = z
  .string()
  .regex(/^[a-z0-9-]+$/, "partId must be lowercase kebab-case");

export const IRPartTransformSchema = z.object({
  position: Vec3Schema.default([0, 0, 0]),
  rotationDeg: Vec3Schema.default([0, 0, 0]),
});

export const IRCalloutSpecSchema = z.object({
  label: z.string().min(1),
  summary: z.string().min(1),
  nominalSpec: z.string().optional(),
  anchorLocal: Vec3Schema.default([0, 0, 0]),
});

export const IRPartSpecSchema = z.object({
  partId: PartIdSchema,
  subsystem: z.string().min(1),
  sourceFile: z.string().min(1),
  colorHex: z
    .string()
    .regex(/^#[0-9a-fA-F]{6}$/)
    .optional(),
  transform: IRPartTransformSchema.default({
    position: [0, 0, 0],
    rotationDeg: [0, 0, 0],
  }),
  /** Optional [dx, dy, dz] envelope check in mm; omitted by default to prevent resize drift. */
  expectedBoundsMm: Vec3Schema.optional(),
  minWallMm: z.number().positive().optional(),
  explodeVector: Vec3Schema.default([0, 0, 0]),
  explodeOrder: z.number().int().min(0).default(0),
  cutawayGroup: z.string().optional(),
  callout: IRCalloutSpecSchema,
});

export const IRMateConstraintSchema = z.object({
  partA: PartIdSchema,
  partB: PartIdSchema,
  fitType: z.enum(["clearance", "sliding", "press", "fastened"]),
  minGapMm: z.number(),
  maxOverlapMm: z.number().nonnegative(),
});

export const IRFaultEdgeSchema = z.object({
  fromPartId: PartIdSchema,
  toPartId: PartIdSchema,
  faultMode: z.string().min(1),
  severity: z.enum(["critical", "degraded", "warning"]),
  mechanism: z.string().optional(),
  symptom: z.string().min(1),
});

export const FaultCADIRSchema = z.object({
  schemaVersion: z.literal("1.0.0"),
  machineId: PartIdSchema,
  title: z.string().min(1),
  units: z.literal("mm"),
  kernel: z.enum(["sculta", "loon-vcad"]).default("sculta"),
  parts: z.array(IRPartSpecSchema).min(1),
  mates: z.array(IRMateConstraintSchema).default([]),
  faultGraph: z.array(IRFaultEdgeSchema).default([]),
});

export type Vec3 = z.infer<typeof Vec3Schema>;
export type IRPartSpec = z.infer<typeof IRPartSpecSchema>;
export type IRMateConstraint = z.infer<typeof IRMateConstraintSchema>;
export type IRFaultEdge = z.infer<typeof IRFaultEdgeSchema>;
export type FaultCADIR = z.infer<typeof FaultCADIRSchema>;
