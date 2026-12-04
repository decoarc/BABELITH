import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { BrowserRouter, Route, Routes } from "react-router";
import { ApiError, onSessionLost } from "./api/client";
import { useLiveEvents } from "./api/events";
import { Layout } from "./components/Layout";
import { NoSession } from "./components/NoSession";
import { t } from "./i18n/pt-BR";
import { Dashboard } from "./pages/Dashboard";
import { JobDetail } from "./pages/JobDetail";
import { Placeholder } from "./pages/Placeholder";
import { Queue } from "./pages/Queue";

function makeClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 5_000,
        retry: (count, error) =>
          !(error instanceof ApiError && error.status >= 400 && error.status < 500) && count < 2,
      },
    },
  });
}

function LiveEvents() {
  useLiveEvents();
  return null;
}

export function App() {
  const [client] = useState(makeClient);
  const [lost, setLost] = useState(false);
  useEffect(() => onSessionLost(() => setLost(true)), []);
  if (lost) return <NoSession />;
  return (
    <QueryClientProvider client={client}>
      <LiveEvents />
      <BrowserRouter>
        <Routes>
          <Route element={<Layout />}>
            <Route index element={<Dashboard />} />
            <Route path="biblioteca" element={<Placeholder title={t.nav.library} />} />
            <Route path="novo" element={<Placeholder title={t.nav.newJob} />} />
            <Route path="fila" element={<Queue />} />
            <Route path="fila/:jobId" element={<JobDetail />} />
          </Route>
        </Routes>
      </BrowserRouter>
    </QueryClientProvider>
  );
}
