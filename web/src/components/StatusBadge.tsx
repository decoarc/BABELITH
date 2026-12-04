import {
  Ban,
  CircleCheck,
  CircleDashed,
  CircleX,
  Clock,
  Eye,
  LoaderCircle,
  Pause,
  TriangleAlert,
  type LucideIcon,
} from "lucide-react";
import { t } from "../i18n/pt-BR";

type Tone = "neutral" | "active" | "danger" | "review" | "ok" | "warn";

const STATES: Record<string, { icon: LucideIcon; tone: Tone }> = {
  queued: { icon: Clock, tone: "neutral" },
  running: { icon: LoaderCircle, tone: "active" },
  pausing: { icon: Pause, tone: "neutral" },
  paused: { icon: Pause, tone: "neutral" },
  cancelling: { icon: Ban, tone: "neutral" },
  cancelled: { icon: Ban, tone: "neutral" },
  failed: { icon: CircleX, tone: "danger" },
  needs_review: { icon: Eye, tone: "review" },
  completed: { icon: CircleCheck, tone: "ok" },
  completed_with_warnings: { icon: TriangleAlert, tone: "warn" },
};

const TONE: Record<Tone, string> = {
  neutral: "text-ink-2",
  active: "text-carbon",
  danger: "text-pencil",
  review: "bg-pink text-pink-ink px-1.5 -mx-1.5 rounded-xs",
  ok: "text-ok",
  warn: "text-warn",
};

/** Job state as icon plus words: never colour alone. */
export function StatusBadge({ state }: { state: string }) {
  const spec = STATES[state] ?? { icon: CircleDashed, tone: "neutral" as Tone };
  const Icon = spec.icon;
  return (
    <span
      className={`inline-flex items-center gap-1.5 text-sm font-semibold whitespace-nowrap ${TONE[spec.tone]}`}
    >
      <Icon aria-hidden="true" className="size-3.5 shrink-0" strokeWidth={2.25} />
      {t.job.state[state] ?? state}
    </span>
  );
}
