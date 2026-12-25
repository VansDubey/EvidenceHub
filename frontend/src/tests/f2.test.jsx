import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { AppProviders, AppRoutes } from "../App.jsx";
import { DataState } from "../components/DataState.jsx";

function renderOverview() {
  return render(
    <MemoryRouter initialEntries={["/"]}>
      <AppProviders initialUser={{ id: "user-[id]", name: "[User]", email: "[Email]", role: "user" }}>
        <AppRoutes />
      </AppProviders>
    </MemoryRouter>,
  );
}

describe("F2 topic overview", () => {
  it("shows the specified KPI labels and figures", async () => {
    renderOverview();
    await screen.findByText("Unique articles", { selector: ".kpi-label" }, { timeout: 5000 });

    expect(screen.getByText("Unique articles", { selector: ".kpi-label" })).toBeTruthy();
    expect(screen.getByText("53,200", { selector: ".kpi-number" })).toBeTruthy();
    expect(screen.getByText("Topic associations", { selector: ".kpi-label" })).toBeTruthy();
    expect(screen.getByText("53,303", { selector: ".kpi-number" })).toBeTruthy();
    expect(screen.getByText("Abstract coverage", { selector: ".kpi-label" })).toBeTruthy();
    expect(screen.getByText("95.6%", { selector: ".kpi-number" })).toBeTruthy();
    expect(screen.getByText("50,847 unique articles with an abstract")).toBeTruthy();
    expect(screen.getByText("Topics", { selector: ".kpi-label" })).toBeTruthy();
    expect(screen.getByText("5", { selector: ".kpi-number" })).toBeTruthy();
    expect(screen.getByText("Snapshot run 20261220T054033Z")).toBeTruthy();
  });

  it("shows the fixed topic counts as unique articles", async () => {
    renderOverview();
    await waitFor(() => expect(screen.getByLabelText("22,212 unique articles")).toBeTruthy(), { timeout: 5000 });

    expect(screen.getByLabelText("16,526 unique articles")).toBeTruthy();
    expect(screen.getByLabelText("13,411 unique articles")).toBeTruthy();
    expect(screen.getByLabelText("917 unique articles")).toBeTruthy();
    expect(screen.getByLabelText("237 unique articles")).toBeTruthy();
    expect(screen.getByText("Trends and counts cover all articles. Chat and dossiers search the embedded sample of 8,000 abstracts.")).toBeTruthy();
  });

  it("labels both charts and unknown-year counts from synthetic response flags", async () => {
    renderOverview();
    await screen.findByText(/Unknown year: 296 unique articles/);

    expect(screen.getAllByText("Synthetic data")).toHaveLength(2);
    const chartSummary = screen.getByText(/Synthetic data\. Publications per year/);
    expect(chartSummary.className).toContain("sr-only");
    expect(chartSummary.textContent).toContain("BRCA1: 2021: 1120 unique articles");
    expect(chartSummary.textContent).toContain("TP53: 2021: 48 unique articles, 2022: 53");
    expect(screen.getByText("MeSH term A")).toBeTruthy();
  });

  it("exposes loading, empty, and error data states", () => {
    const { rerender } = render(<DataState status="loading" />);
    expect(screen.getByRole("status", { name: "Loading content" })).toBeTruthy();

    rerender(<DataState status="empty" title="No trend rows" message="No values are available." />);
    expect(screen.getByRole("status").textContent).toContain("No values are available.");

    rerender(<DataState status="error" title="Trend unavailable" message="Please retry." />);
    expect(screen.getByRole("alert").textContent).toContain("Please retry.");
  });
});
