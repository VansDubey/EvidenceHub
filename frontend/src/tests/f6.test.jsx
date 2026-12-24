import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { delay, http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { AppProviders } from "../App.jsx";
import { ArticleExplorerPage } from "../features/articles/ArticleExplorerPage.jsx";
import { ResearchChatPage } from "../features/chat/ResearchChatPage.jsx";
import { DossierDetailPage, DossiersPage } from "../features/dossiers/DossiersPage.jsx";
import { QualityPage } from "../features/quality/QualityPage.jsx";
import { TopicOverviewPage } from "../features/topics/TopicOverviewPage.jsx";
import { dossiers } from "../mocks/fixtures.js";
import { server } from "../mocks/server.js";

const user = { id: "user-[id]", name: "[User]", email: "[Email]", role: "user" };

function renderPage(element, path = "/") {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AppProviders initialUser={user}>{element}</AppProviders>
    </MemoryRouter>,
  );
}

function renderDossierDetail(id = "dossier-pending-[id]") {
  return renderPage(
    <Routes><Route path="/dossiers/:id" element={<DossierDetailPage />} /></Routes>,
    `/dossiers/${id}`,
  );
}

describe("F6 quality table and data states", () => {
  it("shows the requested quality columns and a labelled placeholder status", async () => {
    renderPage(<QualityPage />, "/quality");
    await screen.findByText("[Quality check]", { selector: "th" });
    for (const heading of ["Check name", "Checked", "Passed", "Failed", "Last run", "Status"]) {
      expect(screen.getByRole("columnheader", { name: heading })).toBeTruthy();
    }
    expect(screen.getAllByText("Placeholder", { selector: ".quality-status-badge" })).toHaveLength(2);
    expect(screen.getByText("Placeholder quality results")).toBeTruthy();
  });

  it("shows loading, empty, and error states on the quality data view", async () => {
    server.use(http.get("*/quality", async () => {
      await delay(80);
      return HttpResponse.json({ items: [] });
    }));
    const emptyView = renderPage(<QualityPage />, "/quality");
    expect(screen.getByRole("status", { name: "Loading content" })).toBeTruthy();
    expect(await screen.findByText("No quality check records are available.")).toBeTruthy();
    emptyView.unmount();

    server.use(http.get("*/quality", () => HttpResponse.json({ detail: "[Mock error]" }, { status: 500 })));
    renderPage(<QualityPage />, "/quality");
    expect(await screen.findByText("Quality checks could not be loaded.")).toBeTruthy();
    expect(screen.getByRole("alert")).toBeTruthy();
  });

  it("shows loading, empty, and error states on article results", async () => {
    server.use(http.get(/\/articles$/, async () => {
      await delay(80);
      return HttpResponse.json({ items: [], page: 1, page_size: 20, total: 0, has_next: false, has_previous: false });
    }));
    const emptyView = renderPage(<ArticleExplorerPage />, "/articles");
    expect(screen.getByRole("status", { name: "Loading content" })).toBeTruthy();
    expect(await screen.findByText("No placeholder record matches these filters.")).toBeTruthy();
    emptyView.unmount();

    server.use(http.get(/\/articles$/, () => HttpResponse.json({ detail: "[Mock error]" }, { status: 500 })));
    renderPage(<ArticleExplorerPage />, "/articles");
    expect(await screen.findByText("Article results could not be loaded.")).toBeTruthy();
    expect(screen.getByRole("alert")).toBeTruthy();
  });

  it("shows overview loading, empty, and error states from the topics view", async () => {
    server.use(http.get(/\/topics$/, async () => {
      await delay(80);
      return HttpResponse.json({ items: [], page: 1, page_size: 0, total: 0 });
    }));
    const emptyView = renderPage(<TopicOverviewPage />);
    expect(screen.getAllByRole("status", { name: "Loading content" }).length).toBeGreaterThan(0);
    expect(await screen.findByText("No topic records are available.")).toBeTruthy();
    emptyView.unmount();

    server.use(http.get(/\/topics$/, () => HttpResponse.json({ detail: "[Mock error]" }, { status: 500 })));
    renderPage(<TopicOverviewPage />);
    await waitFor(() => expect(screen.getAllByRole("alert").length).toBeGreaterThan(0));
    expect(screen.getByText("Topic counts could not be loaded.")).toBeTruthy();
  });

  it("shows loading, empty, and error states on the dossier detail view", async () => {
    server.use(http.get(/\/dossiers\/[^/]+$/, async () => {
      await delay(80);
      return HttpResponse.json(dossiers[1]);
    }));
    const loadedView = renderDossierDetail();
    expect(screen.getByRole("status", { name: "Loading content" })).toBeTruthy();
    expect(await screen.findByRole("heading", { name: "[Pending dossier title]" })).toBeTruthy();
    loadedView.unmount();

    server.use(http.get(/\/dossiers\/[^/]+$/, () => HttpResponse.json(null)));
    const emptyView = renderDossierDetail();
    expect(await screen.findByText("This placeholder dossier has no detail record.")).toBeTruthy();
    emptyView.unmount();

    server.use(http.get(/\/dossiers\/[^/]+$/, () => HttpResponse.json({ detail: "[Mock error]" }, { status: 500 })));
    renderDossierDetail();
    expect(await screen.findByText("The dossier could not be loaded.")).toBeTruthy();
    expect(screen.getByRole("alert")).toBeTruthy();
  });

  it("shows loading, empty, and error states in the dossier audit tab", async () => {
    server.use(http.get(/\/dossiers\/[^/]+\/audit$/, async () => {
      await delay(80);
      return HttpResponse.json({ items: [] });
    }));
    const emptyView = renderDossierDetail();
    await screen.findByRole("heading", { name: "[Pending dossier title]" });
    fireEvent.click(screen.getByRole("tab", { name: "Audit log" }));
    expect(screen.getByRole("status", { name: "Loading content" })).toBeTruthy();
    expect(await screen.findByText("No audit events are recorded for this placeholder dossier.")).toBeTruthy();
    emptyView.unmount();

    server.use(http.get(/\/dossiers\/[^/]+\/audit$/, () => HttpResponse.json({ detail: "[Mock error]" }, { status: 500 })));
    renderDossierDetail();
    await screen.findByRole("heading", { name: "[Pending dossier title]" });
    fireEvent.click(screen.getByRole("tab", { name: "Audit log" }));
    expect(await screen.findByText("The audit log could not be loaded.")).toBeTruthy();
    expect(screen.getByRole("alert")).toBeTruthy();
  });

  it("uses loading, empty, and error states for chat sources", async () => {
    server.use(http.post("*/chat", async ({ request }) => {
      await delay(80);
      const body = await request.json();
      return HttpResponse.json({ id: "message-[id]", role: "assistant", text: "[Assistant answer]", question: body.question, topic_id: body.topic_id, citations: [], steps: [], not_found: true });
    }));
    const loadingView = renderPage(<ResearchChatPage />, "/chat");
    const question = await screen.findByLabelText("Question");
    fireEvent.change(question, { target: { value: "[Question]" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByRole("status", { name: "Loading content" })).toBeTruthy();
    expect(await screen.findByText("No supporting sources were found in the embedded sample of 8,000 abstracts.")).toBeTruthy();
    loadingView.unmount();

    server.use(http.post("*/chat", () => HttpResponse.json({ detail: "[Mock error]" }, { status: 500 })));
    renderPage(<ResearchChatPage />, "/chat");
    const failedQuestion = await screen.findByLabelText("Question");
    fireEvent.change(failedQuestion, { target: { value: "[Question]" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("The placeholder source records could not be loaded.")).toBeTruthy();
  });
});
