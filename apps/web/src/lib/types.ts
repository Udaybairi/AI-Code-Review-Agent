import type { components } from "./api-types";

type S = components["schemas"];
export type Finding = S["FindingOut"];
export type ReviewDetail = S["ReviewDetail"];
export type ReviewSummary = S["ReviewSummary"];
export type FileInfo = S["FileInfo"];
export type FileContent = S["FileContent"];
export type TelemetryRow = S["TelemetryRow"];
export type Limits = S["Limits"];
export type Counts = S["Counts"];
export type ReviewEvent = S["Event"];

/** Report summary (free-form JSON produced by report_generation). */
export type ReportSummary = {
  counts: Counts;
  by_category: Record<string, number>;
  health_score: number;
  files_reviewed: number;
  files_skipped: { path: string; reason: string }[];
  skipped_agents: string[];
  degraded: boolean;
  degraded_reason: string | null;
  agent_failures: number;
  rejected_llm_findings: { agent: string; reason: string; count: number }[];
  config: { llm_provider?: string; models?: Record<string, string>; mode?: string };
};

/** Everything the review view needs; the demo pages load it from static JSON. */
export type ReviewBundle = {
  detail: ReviewDetail;
  files: FileInfo[];
  contents: Record<string, FileContent>;
  findings: Finding[];
  report: ReportSummary | null;
  telemetry: TelemetryRow[];
  description?: string;
};
