import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test.describe("Sprint 0 SPA smoke & WCAG 2.1 AA gate (ADR-0014)", () => {
  test("renders accessible shell with zero serious axe violations and zero web-storage tokens", async ({
    page,
  }) => {
    await page.goto("/");

    await expect(page.getByRole("heading", { level: 1, name: "AegisGraph" })).toBeVisible();

    const storageSnapshot = await page.evaluate(() => ({
      localStorageKeys: Object.keys(window.localStorage),
      sessionStorageKeys: Object.keys(window.sessionStorage),
    }));
    expect(storageSnapshot.localStorageKeys).toEqual([]);
    expect(storageSnapshot.sessionStorageKeys).toEqual([]);

    const accessibilityScan = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"])
      .analyze();

    const blockingViolations = accessibilityScan.violations.filter(
      (violation) => violation.impact === "critical" || violation.impact === "serious",
    );
    expect(blockingViolations).toEqual([]);
  });
});
