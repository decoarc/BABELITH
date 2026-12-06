import { useEffect, useState } from "react";

declare global {
  interface Window {
    pywebview?: {
      api: {
        choose_folder: () => Promise<string | null>;
        choose_video: () => Promise<string | null>;
      };
    };
  }
}

export function useDesktopReady(): boolean {
  const [ready, setReady] = useState(() => window.pywebview?.api != null);
  useEffect(() => {
    const onReady = () => setReady(true);
    window.addEventListener("pywebviewready", onReady);
    return () => window.removeEventListener("pywebviewready", onReady);
  }, []);
  return ready;
}

export function onDesktopVideoDrop(callback: (path: string) => void): () => void {
  const receive = (event: Event) => {
    if (event instanceof CustomEvent && typeof event.detail === "string") callback(event.detail);
  };
  window.addEventListener("babelith:video-drop", receive);
  return () => window.removeEventListener("babelith:video-drop", receive);
}
