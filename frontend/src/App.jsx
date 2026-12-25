import { lazy, Suspense, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation } from "react-router-dom";
import { AuthProvider, useAuth } from "./auth/AuthContext.jsx";
import { RouteAwareLayout } from "./components/RouteAwareLayout.jsx";
import { DataState } from "./components/DataState.jsx";

function lazyNamed(importModule, exportName) {
  return lazy(() => importModule().then((module) => ({ default: module[exportName] })));
}

const LoginPage = lazyNamed(() => import("./auth/LoginPage.jsx"), "LoginPage");
const ArticleExplorerPage = lazyNamed(() => import("./features/articles/ArticleExplorerPage.jsx"), "ArticleExplorerPage");
const DossiersPage = lazyNamed(() => import("./features/dossiers/DossiersPage.jsx"), "DossiersPage");
const DossierDetailPage = lazyNamed(() => import("./features/dossiers/DossiersPage.jsx"), "DossierDetailPage");
const ResearchChatPage = lazyNamed(() => import("./features/chat/ResearchChatPage.jsx"), "ResearchChatPage");
const QualityPage = lazyNamed(() => import("./features/quality/QualityPage.jsx"), "QualityPage");
const TopicOverviewPage = lazyNamed(() => import("./features/topics/TopicOverviewPage.jsx"), "TopicOverviewPage");

function RouteLoading() {
  return <main className="route-loading"><DataState status="loading" /></main>;
}

function LazyRoute({ children }) {
  return <Suspense fallback={<RouteLoading />}>{children}</Suspense>;
}

export function AppProviders({ children, initialUser = null }) {
  const [queryClient] = useState(() => new QueryClient({
    defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
  }));

  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider initialUser={initialUser}>{children}</AuthProvider>
    </QueryClientProvider>
  );
}

function RequireAuth() {
  const { user } = useAuth();
  const location = useLocation();
  return user ? <Outlet /> : <Navigate to="/login" replace state={{ from: location }} />;
}

function ForbiddenPage() {
  return (
    <main className="message-screen">
      <section className="card message-card">
        <p className="eyebrow">403</p>
        <h1>Access denied</h1>
        <p>Your account does not have permission to view this page.</p>
        <a className="button button-primary" href="/">Back to overview</a>
      </section>
    </main>
  );
}

function NotFoundPage() {
  return (
    <main className="message-screen">
      <section className="card message-card">
        <p className="eyebrow">404</p>
        <h1>Page not found</h1>
        <p>The page you requested does not exist.</p>
        <a className="button button-primary" href="/">Back to overview</a>
      </section>
    </main>
  );
}

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LazyRoute><LoginPage /></LazyRoute>} />
      <Route path="/403" element={<ForbiddenPage />} />
      <Route element={<RequireAuth />}>
        <Route element={<RouteAwareLayout />}>
          <Route index element={<LazyRoute><TopicOverviewPage /></LazyRoute>} />
          <Route path="articles" element={<LazyRoute><ArticleExplorerPage /></LazyRoute>} />
          <Route path="chat" element={<LazyRoute><ResearchChatPage /></LazyRoute>} />
          <Route path="dossiers" element={<LazyRoute><DossiersPage /></LazyRoute>} />
          <Route path="dossiers/:id" element={<LazyRoute><DossierDetailPage /></LazyRoute>} />
          <Route path="quality" element={<LazyRoute><QualityPage /></LazyRoute>} />
        </Route>
      </Route>
      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AppProviders>
        <AppRoutes />
      </AppProviders>
    </BrowserRouter>
  );
}
