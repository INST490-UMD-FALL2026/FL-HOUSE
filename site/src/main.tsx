import { StrictMode, lazy, Suspense, Component, type ErrorInfo, type ReactNode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, Routes, Route, Navigate, useLocation } from "react-router-dom";
import { QueryCache, QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { APIError, getJSON } from "./lib/api";
import type { Bootstrap } from "./types";
import { WorkspaceProvider } from "./workspace";
import { legacyDiscoveryTarget } from "./lib/discovery";
import "./styles/base.css";
import "./app/App.css";
import { failure } from "./lib/failure";

const App = lazy(() => import("./app/App"));

class ErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };
  static getDerivedStateFromError(error: Error) {
    return { error };
  }
  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("FL-HOUSE: the page could not be drawn.", error, info.componentStack);
  }
  render() {
    return this.state.error ? (
      <div className="startup">
        <h1 className="display">This page couldn't be drawn.</h1>
        <p>Nothing in the data has changed. Reloading usually fixes it.</p>
        <button className="btn" onClick={() => location.reload()}>
          Reload the page
        </button>
      </div>
    ) : (
      this.props.children
    );
  }
}

const client = new QueryClient({

  queryCache: new QueryCache({
    onError: (error, query) =>
      (error instanceof APIError && error.status === 404 ? console.info : console.error)(
        "FL-HOUSE: a data request failed.",
        { request: query.queryKey, status: error instanceof APIError ? error.status : "no response" },
        error,
      ),
  }),
  defaultOptions: {
    queries: { staleTime: 300000, retry: 1, refetchOnWindowFocus: false },
  },
});

function Redirect() {
  const location = useLocation();
  return (
    <Navigate
      to={legacyDiscoveryTarget(
        location.pathname,
        new URLSearchParams(location.search),
        location.hash,
      )}
      replace
    />
  );
}

function Root() {
  const query = useQuery({
    queryKey: ["bootstrap"],
    queryFn: ({ signal }) => getJSON<Bootstrap>("/bootstrap", signal),
    staleTime: Infinity,
  });
  if (query.isPending)
    return (
      <div className="startup">
        <p className="label">FL-HOUSE</p>
        <h1 className="display">Loading the public records…</h1>
        <p role="status">Reading the tract estimates and property counts.</p>
      </div>
    );
  if (query.error)
    return (
      <div className="startup">
        <p className="label">FL-HOUSE</p>
        <h1 className="display">The data didn't load.</h1>
        <p role="alert">{failure(query.error, "The page's data")}</p>
        <button className="btn" onClick={() => void query.refetch()}>
          Try again
        </button>
      </div>
    );
  return (
    <WorkspaceProvider data={query.data}>
      <Suspense
        fallback={
          <div className="startup" role="status">
            <p className="label">FL-HOUSE</p>
            <h1 className="display">Opening the page…</h1>
          </div>
        }
      >
        <Routes>
          <Route path="/workspace/" element={<App />} />
          <Route path="*" element={<Redirect />} />
        </Routes>
      </Suspense>
    </WorkspaceProvider>
  );
}

const BASE = window.location.pathname.includes("/workspace")
  ? window.location.pathname.slice(0, window.location.pathname.indexOf("/workspace"))
  : "";

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <ErrorBoundary>
      <QueryClientProvider client={client}>
        <BrowserRouter basename={BASE || undefined}>
          <Root />
        </BrowserRouter>
      </QueryClientProvider>
    </ErrorBoundary>
  </StrictMode>,
);
