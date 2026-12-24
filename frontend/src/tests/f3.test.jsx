import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { AppProviders, AppRoutes } from "../App.jsx";

function renderExplorer() {
  return render(
    <MemoryRouter initialEntries={["/articles"]}>
      <AppProviders initialUser={{ id: "user-[id]", name: "[User]", email: "[Email]", role: "user" }}>
        <AppRoutes />
      </AppProviders>
    </MemoryRouter>,
  );
}

describe("F3 abstract explorer", () => {
  it("filters through the mocked API and shows an empty state for a non-matching year", async () => {
    renderExplorer();
    await screen.findAllByText("PMID [id]");

    fireEvent.change(screen.getByLabelText("Search articles"), { target: { value: "no matching placeholder" } });
    await waitFor(() => expect(screen.getByRole("status").textContent).toContain("No placeholder record matches these filters."));
    fireEvent.change(screen.getByLabelText("Search articles"), { target: { value: "[Article title]" } });
    expect((await screen.findAllByText("PMID [id]")).length).toBeGreaterThan(0);

    fireEvent.change(screen.getByLabelText("Topic"), { target: { value: "1" } });
    fireEvent.change(screen.getByLabelText("Publication type"), { target: { value: "[Publication type]" } });
    fireEvent.change(screen.getByLabelText("Abstract presence"), { target: { value: "true" } });
    fireEvent.change(screen.getByLabelText("Chat corpus"), { target: { value: "true" } });
    expect((await screen.findAllByText("PMID [id]")).length).toBeGreaterThan(0);

    fireEvent.change(screen.getByLabelText("From"), { target: { value: "2020" } });
    await waitFor(() => expect(screen.getByRole("status").textContent).toContain("No placeholder record matches these filters."));
  });

  it("requests subsequent pages through MSW pagination metadata", async () => {
    renderExplorer();
    expect(await screen.findByText("Page 1")).toBeTruthy();
    const nextButton = screen.getByRole("button", { name: "Next page" });
    expect(nextButton.disabled).toBe(false);
    fireEvent.click(nextButton);
    expect(await screen.findByText("Page 2")).toBeTruthy();
    expect(screen.getByRole("button", { name: "Next page" }).disabled).toBe(true);
  });

  it("opens article details and restores focus to the opener on Escape", async () => {
    renderExplorer();
    await screen.findAllByText("PMID [id]");
    const openers = screen.getAllByRole("button", { name: "[Article title]" });
    const opener = openers[0];
    opener.focus();
    fireEvent.click(opener);

    const dialog = await screen.findByRole("dialog", { name: "[Article title]" });
    expect(within(dialog).getByText("[Abstract section]")).toBeTruthy();
    expect(within(dialog).getByText("[Author]")).toBeTruthy();
    expect(within(dialog).getByText("[MeSH term]")).toBeTruthy();
    expect(within(dialog).getByText("Date precision")).toBeTruthy();
    expect(within(dialog).getByText("DOI link unavailable for placeholder record")).toBeTruthy();
    expect(within(dialog).getByText("PubMed link unavailable for placeholder PMID")).toBeTruthy();

    fireEvent.keyDown(document, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog")).toBeNull());
    expect(document.activeElement).toBe(opener);
  });
});
