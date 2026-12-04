import { t } from "../i18n/pt-BR";

export type JobAction = "pause" | "resume" | "cancel" | "retry";

const VALID: Record<JobAction, readonly string[]> = {
  pause: ["queued", "running"],
  resume: ["paused", "cancelled"],
  cancel: ["queued", "running", "paused", "pausing"],
  retry: ["failed"],
};

/** Mirrors application/jobs.py; the server stays the authority (409 CONFLICT otherwise). */
export function canDo(action: JobAction, state: string): boolean {
  return VALID[action].includes(state);
}

export function whyNot(action: JobAction, state: string): string | undefined {
  return canDo(action, state) ? undefined : t.queue.why[action];
}
