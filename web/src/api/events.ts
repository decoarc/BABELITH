/** One EventSource per app: job events invalidate snapshots, worker and operation events are
 * snapshots themselves (ADR 0009 §8). */
import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { API_BASE, api } from "./client";
import type { Operation, Worker } from "./types";

type JobEvent = { job_id: string };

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
    const es = new EventSource(`${API_BASE}/events`);
    let broken = false;
    es.addEventListener("job", (e) => {
      const ev = parse<JobEvent>(e as MessageEvent);
      if (!ev) return;
      void qc.invalidateQueries({ queryKey: ["jobs"] });
      void qc.invalidateQueries({ queryKey: ["job", ev.job_id] });
      void qc.invalidateQueries({ queryKey: ["summary"] });
      void qc.invalidateQueries({ queryKey: ["courses"] });
    });
    es.addEventListener("worker", (e) => {
      const w = parse<Worker>(e as MessageEvent);
      if (w) qc.setQueryData(["worker"], w);
    });
    es.addEventListener("operation", (e) => {
      const op = parse<Operation>(e as MessageEvent);
      if (op) qc.setQueryData(["operation", op.id], op);
    });
    es.addEventListener("reset", () => void qc.invalidateQueries());
    es.onopen = () => {
      if (broken) void qc.invalidateQueries();
      broken = false;
    };
    es.onerror = () => {
      // EventSource hides the status: a plain GET tells a restart (401 → NoSession) apart.
      broken = true;
      api.get("/worker").catch(() => undefined);
    };
    return () => es.close();
  }, [qc]);
}
