import { z } from "zod";
import { IRFaultEdgeSchema, PartIdSchema, Vec3Schema } from "./ir.js";

export const BoundingBoxSchema = z.object({
  min: Vec3Schema,
  max: Vec3Schema,
});

export const ManifestPartSchema = z.object({
  partId: PartIdSchema,
  nodeName: z.string().min(1),
  parentId: PartIdSchema.nullable().default(null),
  subsystem: z.string().min(1),
  colorHex: z
    .string()
    .regex(/^#[0-9a-fA-F]{6}$/)
    .optional(),
  explodeVector: Vec3Schema,
  explodeOrder: z.number().int().min(0),
  cutawayGroup: z.string().optional(),
  callout: z.object({
    label: z.string().min(1),
    summary: z.string().min(1),
    nominalSpec: z.string().optional(),
    anchorWorld: Vec3Schema,
  }),
});

export const VerificationReceiptSchema = z.object({
  engine: z.enum(["sculta+bvh", "sculta+vcad-brep", "sculta-strict"]),
  watertight: z.boolean(),
  minClearanceMm: z.number(),
  maxPenetrationMm: z.number(),
  passed: z.boolean(),
  irHash: z.string().min(1),
  verifiedAt: z.string().datetime(),
});

export const AssemblyManifestSchema = z.object({
  schemaVersion: z.literal("1.0.0"),
  machineId: PartIdSchema,
  title: z.string().min(1),
  units: z.literal("mm"),
  boundingBox: BoundingBoxSchema,
  parts: z.array(ManifestPartSchema).min(1),
  faultGraph: z.object({
    edges: z.array(IRFaultEdgeSchema),
  }),
  verificationReceipt: VerificationReceiptSchema,
});

export type BoundingBox = z.infer<typeof BoundingBoxSchema>;
export type ManifestPart = z.infer<typeof ManifestPartSchema>;
export type VerificationReceipt = z.infer<typeof VerificationReceiptSchema>;
export type AssemblyManifest = z.infer<typeof AssemblyManifestSchema>;
