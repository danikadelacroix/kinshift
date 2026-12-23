import type { Shift } from "@/lib/api";
import { statusOf, type Tone } from "@/lib/timeline";

const TONE: Record<Tone, string> = {
  neutral: "text-muted",
  success: "text-success",
  warning: "text-warning",
  danger: "text-danger",
};

/** A shift's status in words. The colour repeats the words, never replaces them. */
export function StatusLabel({ shift }: { shift: Pick<Shift, "status" | "reminded"> }) {
  const { label, tone } = statusOf(shift);
  return <span className={`font-medium ${TONE[tone]}`}>{label}</span>;
}

/** A word with a small square marker beside it (DESIGN.md: state is never
 *  colour alone). `plain` takes the colour of the text around it, for a row
 *  that is already filled. */
export function ToneLabel({ label, tone, plain = false }: { label: string; tone: Tone; plain?: boolean }) {
  return (
    <span className={`inline-flex items-center gap-2 font-medium ${plain ? "" : TONE[tone]}`}>
      <span aria-hidden="true" className="size-2 shrink-0 bg-current" />
      {label}
    </span>
  );
}
