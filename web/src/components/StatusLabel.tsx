import type { Shift } from "@/lib/api";
import { statusOf, type Tone } from "@/lib/timeline";

const TONE: Record<Tone, string> = {
  neutral: "text-muted",
  success: "text-success",
  warning: "text-warning",
  danger: "text-danger",
};

/** A shift's status in words. The colour repeats the words, never replaces them. */
export function StatusLabel({ shift }: { shift: Shift }) {
  const { label, tone } = statusOf(shift);
  return <span className={`font-medium ${TONE[tone]}`}>{label}</span>;
}
