import { fireEvent, render, screen, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { AppProviders } from "../App.jsx";
import { DataState } from "../components/DataState.jsx";
import { ResearchChatPage } from "../features/chat/ResearchChatPage.jsx";
import { server } from "../mocks/server.js";

const user = { id: "user-[id]", name: "[User]", email: "[Email]", role: "user" };

function renderChat() {
  return render(
    <MemoryRouter initialEntries={["/chat"]}>
      <AppProviders initialUser={user}><ResearchChatPage /></AppProviders>
    </MemoryRouter>,
  );
}

async function sendQuestion(value = "[Research question]") {
  const input = await screen.findByLabelText("Question");
  fireEvent.change(input, { target: { value } });
  fireEvent.keyDown(input, { key: "Enter", code: "Enter" });
  await screen.findByRole("article", { name: "Assistant response" });
}

describe("F5 research chat", () => {
  it("sends on Enter and opens a structured citation in the article drawer", async () => {
    renderChat();
    await sendQuestion();
    expect(screen.getByText("[Research question]")).toBeTruthy();
    expect(screen.getByText("[Assistant answer]")).toBeTruthy();
    const citation = screen.getByRole("button", { name: "PMID [id]" });
    fireEvent.click(citation);
    const drawer = await screen.findByRole("dialog", { name: "[Article title]" });
    expect(within(drawer).getByText("[Abstract section]")).toBeTruthy();
  });

  it("shows the temporary not-found treatment and exact message when sources are empty", async () => {
    server.use(http.post("*/chat", async ({ request }) => {
      const body = await request.json();
      return HttpResponse.json({
        id: "message-no-sources-[id]",
        role: "assistant",
        text: "[Assistant answer]",
        question: body.question,
        topic_id: body.topic_id,
        citations: [],
        steps: [],
        not_found: true,
      });
    }));
    renderChat();
    await sendQuestion("[Question with no sources]");
    expect(screen.getAllByText("No sources found")).toHaveLength(2);
    expect(screen.getAllByText("No supporting sources were found in the embedded sample of 8,000 abstracts.")).toHaveLength(2);
  });

  it("toggles the numbered agent trace in the right panel", async () => {
    renderChat();
    await sendQuestion();
    expect(screen.queryByText("[Retrieved source placeholder]")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Show agent steps" }));
    expect(screen.getByText("[Retrieved source placeholder]")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Hide agent steps" }).getAttribute("aria-pressed")).toBe("true");
  });

  it("focuses the question field on slash, but leaves focus alone when typing in a field", async () => {
    renderChat();
    const question = await screen.findByLabelText("Question");
    fireEvent.keyDown(document.body, { key: "/" });
    expect(document.activeElement).toBe(question);

    const topicSelect = await screen.findByLabelText("Topic");
    topicSelect.focus();
    fireEvent.keyDown(topicSelect, { key: "/" });
    expect(document.activeElement).toBe(topicSelect);
  });

  it("creates a placeholder dossier from an assistant response", async () => {
    renderChat();
    await sendQuestion();
    fireEvent.click(screen.getByRole("button", { name: "Create dossier from this question" }));
    expect(await screen.findByText("Placeholder dossier created.")).toBeTruthy();
    expect(screen.getByRole("link", { name: "Open created dossier" }).getAttribute("href")).toBe("/dossiers/dossier-draft-%5Bid%5D");
  });

  it("uses DataState loading, empty, and error presentations", async () => {
    render(<DataState status="loading" />);
    expect(screen.getByRole("status", { name: "Loading content" })).toBeTruthy();
    render(<DataState status="empty" title="No records" message="[Empty state]" />);
    expect(screen.getByText("[Empty state]")).toBeTruthy();
    render(<DataState status="error" title="Unavailable" message="[Error state]" />);
    expect(screen.getByRole("alert").textContent).toContain("[Error state]");
  });

  it("keeps the composer available after a failed chat request", async () => {
    server.use(http.post("*/chat", () => HttpResponse.json({ detail: "[Mock error]" }, { status: 500 })));
    renderChat();
    const input = await screen.findByLabelText("Question");
    fireEvent.change(input, { target: { value: "[Question]" } });
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(await screen.findByText("The placeholder answer could not be loaded. Try again.")).toBeTruthy();
    expect(screen.getByText("The placeholder source records could not be loaded.")).toBeTruthy();
    expect(screen.getByLabelText("Question")).toBeTruthy();
  });
});
