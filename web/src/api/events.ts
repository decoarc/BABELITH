/** One EventSource per tab, closed while the tab is hidden (browsers allow only 6 connections
 * per origin across tabs): job events invalidate snapshots and reach page subscribers; worker
 * and operation events are snapshots themselves (ADR 0009 §8). */
import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { API_BASE, api } from "./client";
import type { Operation, Worker } from "./types";

export type JobEvent = {
  id: number;
  job_id: string;
  type: string;
  task_id?: string | null;
  created_at?: string;
};

const subscribers = new Set<(ev: JobEvent) => void>();

/** Receive every job event of the tab's stream; returns the unsubscribe function. */
export function onJobEvent(fn: (ev: JobEvent) => void): () => void {
  subscribers.add(fn);
  return () => {
    subscribers.delete(fn);
  };
}

function parse<T>(e: MessageEvent): T | null {
  try {
    return JSON.parse(String(e.data)) as T;
  } catch {
    return null;
  }
}

export function useLiveEvents(): void {
  const qc = useQueryClient();
  useEffect(() => {
    let es: EventSource | null = null;
    let broken = false;

    const open = () => {
      const src = new EventSource(`${API_BASE}/events`);
      src.addEventListener("job", (e) => {
        const ev = parse<JobEvent>(e as MessageEvent);
        if (!ev) return;
        void qc.invalidateQueries({ queryKey: ["jobs"] });
        void qc.invalidateQueries({ queryKey: ["job", ev.job_id] });
        void qc.invalidateQueries({ queryKey: ["issues", ev.job_id] });
        void qc.invalidateQueries({ queryKey: ["summary"] });
        void qc.invalidateQueries({ queryKey: ["courses"] });
        void qc.invalidateQueries({ queryKey: ["course"] });
        for (const fn of subscribers) fn(ev);
      });
      src.addEventListener("worker", (e) => {
        const w = parse<Worker>(e as MessageEvent);
        if (w) qc.setQueryData(["worker"], w);
      });
      src.addEventListener("operation", (e) => {
        const op = parse<Operation>(e as MessageEvent);
        if (op) qc.setQueryData(["operation", op.id], op);
      });
      src.addEventListener("reset", () => void qc.invalidateQueries());
      src.onopen = () => {
        if (broken) void qc.invalidateQueries();
        broken = false;
      };
      src.onerror = () => {
        // EventSource hides the status: a plain GET tells a restart (401 → NoSession) apart.
        broken = true;
        api.get("/worker").catch(() => undefined);
      };
      es = src;
    };

    const onVisibility = () => {
      if (document.hidden) {
        es?.close();
        es = null;
      } else if (es === null) {
        open(); // a new stream starts at the tail: reload what changed while hidden
        void qc.invalidateQueries();
      }
    };

    if (!document.hidden) open();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      es?.close();
    };
  }, [qc]);
}
