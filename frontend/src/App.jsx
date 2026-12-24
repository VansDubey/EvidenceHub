import { useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { BrowserRouter, Navigate, Outlet, Route, Routes, useLocation } from "react-router-dom";
import { AuthProvider, useAuth } from "./auth/AuthContext.jsx";
import { LoginPage } from "./auth/LoginPage.jsx";
import { ArticleExplorerPage } from "./features/articles/ArticleExplorerPage.jsx";
import { DossierDetailPage, DossiersPage } from "./features/dossiers/DossiersPage.jsx";
import { ResearchChatPage } from "./features/chat/ResearchChatPage.jsx";
import { QualityPage } from "./features/quality/QualityPage.jsx";
import { TopicOverviewPage } from "./features/topics/TopicOverviewPage.jsx";
import { RouteAwareLayout } from "./components/RouteAwareLayout.jsx";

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
      <Route path="/login" element={<LoginPage />} />
      <Route path="/403" element={<ForbiddenPage />} />
      <Route element={<RequireAuth />}>
        <Route element={<RouteAwareLayout />}>
          <Route index element={<TopicOverviewPage />} />
          <Route path="articles" element={<ArticleExplorerPage />} />
          <Route path="chat" element={<ResearchChatPage />} />
          <Route path="dossiers" element={<DossiersPage />} />
          <Route path="dossiers/:id" element={<DossierDetailPage />} />
          <Route path="quality" element={<QualityPage />} />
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
