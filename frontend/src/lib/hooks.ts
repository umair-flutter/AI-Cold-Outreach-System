"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api";

export function useApi<T = any>(path: string | null, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const reload = useCallback(async () => {
    if (!path) return;
    setLoading(true);
    try {
      setData(await api<T>(path));
      setError(null);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [path, ...deps]);
  useEffect(() => {
    reload();
  }, [reload]);
  return { data, error, loading, reload, setData };
}

export type Job = { id: number; job_type: string; status: string; progress: number; total: number; result: any; error: string };

/** Poll a background job until it finishes. */
export function useJob(onDone?: (job: Job) => void) {
  const [job, setJob] = useState<Job | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);
  const done = useRef(onDone);
  done.current = onDone;
  const track = useCallback((j: Job | null) => {
    if (!j) return;
    setJob(j);
    if (timer.current) clearInterval(timer.current);
    timer.current = setInterval(async () => {
      const next = await api<Job>(`/api/jobs/${j.id}`);
      setJob(next);
      if (next.status === "done" || next.status === "failed") {
        if (timer.current) clearInterval(timer.current);
        done.current?.(next);
      }
    }, 1500);
  }, []);
  useEffect(() => () => { if (timer.current) clearInterval(timer.current); }, []);
  return { job, track, clear: () => setJob(null) };
}
