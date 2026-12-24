import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { delay, http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { AppProviders } from "../App.jsx";
import { DossierDetailPage, DossiersPage } from "../features/dossiers/DossiersPage.jsx";
import { server } from "../mocks/server.js";

const user = { id: "user-[id]", name: "[User]", email: "[Email]", role: "user" };
const approver = { id: "approver-[id]", name: "[Approver]", email: "[Email]", role: "approver" };
function renderList() {
  return render(
    <MemoryRouter initialEntries={["/dossiers"]}>
      <AppProviders initialUser={user}><DossiersPage /></AppProviders>
    </MemoryRouter>,
  );
}

function renderDetail(initialUser, id = "dossier-pending-[id]") {
  return render(
    <MemoryRouter initialEntries={[`/dossiers/${id}`]}>
      <AppProviders initialUser={initialUser}>
        <Routes><Route path="/dossiers/:id" element={<DossierDetailPage />} /></Routes>
      </AppProviders>
    </MemoryRouter>,
  );
}

describe("F4 dossier review", () => {
  it("lists each dossier status badge and labels placeholder dossiers", async () => {
    renderList();
    expect(await screen.findByText("[Draft dossier title]")).toBeTruthy();
    expect(screen.getByText("Placeholder dossiers")).toBeTruthy();
    expect(screen.getByText("Draft")).toBeTruthy();
    expect(screen.getByText("Pending")).toBeTruthy();
    expect(screen.getByText("Approved")).toBeTruthy();
    expect(screen.getByText("Rejected")).toBeTruthy();
  });

  it("never shows approval actions to a user", async () => {
    renderDetail(user);
    await screen.findByRole("heading", { name: "[Pending dossier title]" });
    expect(screen.queryByRole("button", { name: "Approve dossier" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Reject dossier" })).toBeNull();
  });

  it("shows approver actions only for a pending dossier", async () => {
    const pendingRender = renderDetail(approver);
    await screen.findByRole("button", { name: "Approve dossier" });
    expect(screen.getByRole("button", { name: "Reject dossier" })).toBeTruthy();
    pendingRender.unmount();

    renderDetail(approver, "dossier-draft-[id]");
    await screen.findByRole("heading", { name: "[Draft dossier title]" });
    expect(screen.queryByRole("button", { name: "Approve dossier" })).toBeNull();
    expect(screen.queryByRole("button", { name: "Reject dossier" })).toBeNull();
  });

  it("blocks an empty reject comment, then updates status from the mock response", async () => {
    renderDetail(approver);
    const rejectButton = await screen.findByRole("button", { name: "Reject dossier" });
    fireEvent.click(rejectButton);
    expect(await screen.findByText("Enter a rejection comment.")).toBeTruthy();
    expect(screen.getByText("Pending")).toBeTruthy();

    fireEvent.change(screen.getByLabelText("Rejection comment"), { target: { value: "[Review comment]" } });
    fireEvent.click(rejectButton);
    await waitFor(() => expect(screen.getByText("Rejected")).toBeTruthy());
    expect(screen.queryByRole("button", { name: "Approve dossier" })).toBeNull();
  });

  it("opens retrieved citation detail from an evidence row", async () => {
    renderDetail(user);
    const citation = (await screen.findAllByRole("button", { name: "PMID [id]" }))[0];
    fireEvent.click(citation);
    const dialog = await screen.findByRole("dialog", { name: "[Article title]" });
    expect(within(dialog).getByText("[Abstract section]")).toBeTruthy();
  });

  it("edits summary and evidence notes while keeping citation PMIDs read-only", async () => {
    renderDetail(user);
    await screen.findByRole("heading", { name: "[Pending dossier title]" });
    fireEvent.change(screen.getByLabelText("Summary"), { target: { value: "[Updated summary]" } });
    fireEvent.change(within(screen.getByRole("group", { name: "Supporting evidence notes" })).getByLabelText("Evidence note 1"), { target: { value: "[Updated evidence note]" } });
    expect(screen.queryByRole("textbox", { name: /Retrieved PMIDs/ })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Save evidence notes" }));
    expect(await screen.findByText("[Updated summary]")).toBeTruthy();
    expect(await screen.findByText("[Updated evidence note]")).toBeTruthy();
    expect(within(screen.getByRole("group", { name: "Supporting evidence notes" })).getByLabelText("Evidence note 1").value).toBe("[Updated evidence note]");
    expect(screen.getAllByText("[id]", { selector: ".mono-id" })).toHaveLength(2);
  });

  it("shows the agent trace and dossier audit tab panels", async () => {
    renderDetail(user);
    await screen.findByRole("heading", { name: "[Pending dossier title]" });
    fireEvent.click(screen.getByRole("tab", { name: "Agent trace" }));
    expect(screen.getByText("[Retrieval step]")).toBeTruthy();
    fireEvent.click(screen.getByRole("tab", { name: "Audit log" }));
    expect(await screen.findByText("[Status change]")).toBeTruthy();
  });

  it("renders loading, empty, and error states for the dossier list", async () => {
    server.use(http.get("*/dossiers", async () => {
      await delay(100);
      return HttpResponse.json({ items: [] });
    }));
    renderList();
    expect(screen.getByRole("status", { name: "Loading content" })).toBeTruthy();
    expect(await screen.findByText("No dossier records are available.")).toBeTruthy();

    server.use(http.get("*/dossiers", () => HttpResponse.json({ detail: "[Mock error]" }, { status: 500 })));
    renderList();
    expect(await screen.findByRole("alert")).toBeTruthy();
    expect(screen.getByText("The dossier list could not be loaded.")).toBeTruthy();
  });

  it("shows the no-contradiction empty message on a dossier without contradiction records", async () => {
    renderDetail(user, "dossier-approved-[id]");
    await screen.findByRole("heading", { name: "[Approved dossier title]" });
    expect(screen.getByText("No contradicting evidence was retrieved for this dossier.")).toBeTruthy();
  });

  it("approves a pending dossier and updates the returned status", async () => {
    renderDetail(approver);
    fireEvent.click(await screen.findByRole("button", { name: "Approve dossier" }));
    await waitFor(() => expect(screen.getByText("Approved")).toBeTruthy());
    expect(screen.queryByRole("button", { name: "Reject dossier" })).toBeNull();
  });
});
