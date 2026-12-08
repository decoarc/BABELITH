import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { FileVideo2, FolderOpen, Upload } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../api/client";
import type { Operation } from "../api/types";
import { t } from "../i18n/pt-BR";
import { onDesktopVideoDrop, useDesktopReady } from "../lib/desktop";
import { ErrorBox } from "./ErrorBox";
import { ProgressBar } from "./ProgressBar";

type Root = { index: number; path: string };
type ImportItem = { media_id: string | null; message: string | null };

function videoLocation(path: string): { folder: string; name: string } {
  const separator = Math.max(path.lastIndexOf("/"), path.lastIndexOf("\\"));
  const name = path.slice(separator + 1);
  if (separator < 0 || !/\.(mp4|mkv|mov|avi|webm)$/i.test(name)) {
    throw new Error(t.newJob.invalidVideo);
  }
  return { folder: path.slice(0, separator + 1), name };
}

function sameFolder(a: string, b: string): boolean {
  return a.replace(/[\\/]+$/, "").replaceAll("\\", "/").toLocaleLowerCase() ===
    b.replace(/[\\/]+$/, "").replaceAll("\\", "/").toLocaleLowerCase();
}

export function VideoPicker({ onSelect }: { onSelect: (mediaId: string) => void }) {
  const qc = useQueryClient();
  const desktopReady = useDesktopReady();
  const [dragging, setDragging] = useState(false);
  const [filename, setFilename] = useState<string | null>(null);
  const [dialogError, setDialogError] = useState<Error | null>(null);
  const [opId, setOpId] = useState<string | null>(null);
  const begin = useMutation({
    mutationFn: async (path: string) => {
      const { folder, name } = videoLocation(path);
      const roots = await api.get<Root[]>("/import-roots");
      const existing = roots.find((root) => sameFolder(root.path, folder));
      const updated = existing ? roots : await api.post<Root[]>("/import-roots", { path: folder });
      qc.setQueryData(["import-roots"], updated);
      const root = existing ?? updated.find((item) => sameFolder(item.path, folder));
      if (!root) throw new Error(t.newJob.importFailed);
      return api.post<{ operation_id: string }>("/imports/commit", {
        root_index: root.index,
        rel: name,
        recursive: false,
      });
    },
    onSuccess: (result) => setOpId(result.operation_id),
  });
  const operation = useQuery({
    queryKey: ["operation", opId],
    queryFn: () => api.get<Operation>(`/operations/${opId}`),
    enabled: opId !== null,
    refetchInterval: (query) => query.state.data?.state === "running" || !query.state.data ? 1000 : false,
  });
  const result = operation.data?.state === "succeeded" && operation.data.result && "items" in operation.data.result
    ? operation.data.result
    : null;
  const item = result?.items.find((entry: ImportItem) => entry.media_id !== null);
  useEffect(() => {
    if (item?.media_id) onSelect(item.media_id);
  }, [item?.media_id, onSelect]);
  const startImport = begin.mutate;
  const choosing = begin.isPending;
  const operationState = operation.data?.state;
  useEffect(() => onDesktopVideoDrop((path) => {
    if (choosing || operationState === "running") return;
    setDragging(false);
    setFilename(path.slice(Math.max(path.lastIndexOf("/"), path.lastIndexOf("\\")) + 1));
    setOpId(null);
    startImport(path);
  }), [choosing, operationState, startImport]);
  const busy = begin.isPending || (opId !== null && operation.isLoading) || operation.data?.state === "running";
  const failed = result?.items.find((entry: ImportItem) => entry.message)?.message;
  return (
    <section
      aria-label={t.newJob.dropVideo}
      className={`relative mb-4 rounded-sm border border-dashed px-6 py-8 transition-colors ${dragging ? "border-carbon bg-carbon-wash" : "border-rule-2"}`}
      onDragOver={(event) => { event.preventDefault(); setDragging(true); }}
      onDragLeave={() => setDragging(false)}
      onDrop={(event) => { event.preventDefault(); setDragging(false); }}
    >
      <div className="flex flex-wrap items-center gap-5">
        {busy ? (
          <Upload aria-hidden="true" className="size-6 shrink-0 text-ink-2" strokeWidth={1.75} />
        ) : (
          <FileVideo2 aria-hidden="true" className="size-6 shrink-0 text-ink-2" strokeWidth={1.75} />
        )}
        <div className="min-w-0 flex-1">
          <h2 className="text-base font-semibold">{t.newJob.dropVideo}</h2>
          <p className="mt-1 text-sm text-ink-2">{t.newJob.dropHint}</p>
          {filename && <p className="mt-2 truncate text-sm font-semibold" title={filename}>{filename}</p>}
        </div>
        {desktopReady && (
          <button
            type="button"
            className="btn btn-primary"
            disabled={busy}
            onClick={async () => {
              try {
                setDialogError(null);
                const path = await window.pywebview?.api.choose_video();
                if (path) {
                  setFilename(path.slice(Math.max(path.lastIndexOf("/"), path.lastIndexOf("\\")) + 1));
                  setOpId(null);
                  begin.mutate(path);
                }
              } catch (error) {
                setDialogError(error instanceof Error ? error : new Error(t.library.dialogFailed));
              }
            }}
          >
            <FolderOpen aria-hidden="true" className="size-4" />
            {t.newJob.chooseVideo}
          </button>
        )}
      </div>
      {!desktopReady && <p className="mt-4 text-sm text-ink-2">{t.newJob.desktopHint}</p>}
      {busy && <div className="mt-4"><p className="mb-2 text-sm">{t.newJob.importingVideo}</p><ProgressBar done={operation.data?.done ?? 0} total={operation.data?.total ?? null} /></div>}
      {(dialogError ?? begin.error ?? operation.error) && <div className="mt-4"><ErrorBox error={dialogError ?? begin.error ?? operation.error} /></div>}
      {operation.data?.state === "failed" && <div className="mt-4"><ErrorBox error={new Error(operation.data.error?.message ?? t.newJob.importFailed)} /></div>}
      {result && !item && <p role="alert" className="mt-4 text-sm font-semibold text-pencil">{failed ?? t.newJob.importFailed}</p>}
    </section>
  );
}
