import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { AppProviders, AppRoutes } from "../App.jsx";
import { RoleGate } from "../auth/RoleGate.jsx";
import { DataState } from "../components/DataState.jsx";
import { getAccessToken } from "../auth/session.js";

const signedInUser = { id: "user-[id]", name: "[User]", email: "[Email]", role: "user" };

function renderRoute(path, initialUser = signedInUser) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <AppProviders initialUser={initialUser}>
        <AppRoutes />
      </AppProviders>
    </MemoryRouter>,
  );
}

describe("F1 application routes", () => {
  it.each([
    ["/", "Topic overview", "sidebar"],
    ["/articles", "Abstract explorer", "sidebar"],
    ["/quality", "Data quality", "sidebar"],
    ["/chat", "Research chat", "topbar"],
    ["/dossiers", "Dossiers", "topbar"],
    ["/dossiers/dossier-draft-[id]", "[Draft dossier title]", "topbar"],
  ])("renders %s in the %s shell", async (path, heading, shell) => {
    const { container } = renderRoute(path);
    expect(await screen.findByRole("heading", { name: heading }, { timeout: 5000 })).toBeTruthy();
    expect(container.querySelector(`.layout-${shell}`)).toBeTruthy();
  });

  it("renders the login, forbidden, and not-found routes", async () => {
    const login = renderRoute("/login", null);
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
    login.unmount();

    const forbidden = renderRoute("/403", null);
    expect(screen.getByRole("heading", { name: "Access denied" })).toBeTruthy();
    forbidden.unmount();

    renderRoute("/not-a-route", null);
    expect(screen.getByRole("heading", { name: "Page not found" })).toBeTruthy();
  });

  it("redirects a signed-out visitor to login", async () => {
    renderRoute("/articles", null);
    expect(await screen.findByRole("heading", { name: "Sign in" })).toBeTruthy();
  });
});

describe("F1 login", () => {
  it("signs in with a mock user and keeps the token in memory", async () => {
    renderRoute("/login", null);
    fireEvent.change(await screen.findByLabelText("Username"), { target: { value: "user" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "mock-password" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));

    await waitFor(() => expect(screen.getByRole("heading", { name: "Topic overview" })).toBeTruthy());
    expect(screen.getByText("User")).toBeTruthy();
    expect(getAccessToken()).toBe("mock-user-token");
    expect(localStorage.length).toBe(0);
    expect(sessionStorage.length).toBe(0);
  });

  it("supports the mock approver account", async () => {
    renderRoute("/login", null);
    fireEvent.change(await screen.findByLabelText("Username"), { target: { value: "approver" } });
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "mock-password" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    await waitFor(() => expect(screen.getByText("Approver")).toBeTruthy());
  });
});

describe("F1 RoleGate", () => {
  it("hides approver controls from a standard user", () => {
    render(<RoleGate userRole="user"><button type="button">Approve dossier</button></RoleGate>);
    expect(screen.queryByRole("button", { name: "Approve dossier" })).toBeNull();
  });

  it("renders approver controls for the approver role", () => {
    render(<RoleGate userRole="approver"><button type="button">Approve dossier</button></RoleGate>);
    expect(screen.getByRole("button", { name: "Approve dossier" })).toBeTruthy();
  });
});

describe("F1 DataState", () => {
  it("renders the loading skeleton", () => {
    render(<DataState status="loading" />);
    expect(screen.getByRole("status", { name: "Loading content" })).toBeTruthy();
  });

  it("renders the empty state", () => {
    render(<DataState status="empty" title="Nothing here" message="No matching records." />);
    expect(screen.getByRole("status").textContent).toContain("No matching records.");
  });

  it("renders the error state", () => {
    render(<DataState status="error" title="Could not load" message="Try again later." />);
    expect(screen.getByRole("alert").textContent).toContain("Try again later.");
  });
});
