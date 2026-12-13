import { expect, test } from "@playwright/test";

test("a guest can return to the analysis form and prepare a résumé and job description", async ({ page }) => {
  await page.route("/api/me", (route) => route.fulfill({ status: 401 }));
  await page.route("/api/guest/session", async (route) => {
    const request = route.request();
    const isPost = request.method() === "POST";
    const guestCookie = "gid=smoke-guest";
    const hasCookie = (await request.headerValue("cookie"))?.split("; ").includes(guestCookie);
    await route.fulfill({
      headers: isPost ? { "Set-Cookie": `${guestCookie}; Path=/; HttpOnly; SameSite=Lax` } : {},
      json: { established: isPost || !!hasCookie, trial_available: true, run_id: null },
    });
  });

  await page.goto("/start");
  await page.getByRole("button", { name: "Continue as guest" }).click();
  await expect(page).toHaveURL(/\/analyze$/);
  const heading = page.getByRole("heading", { name: "Start a new analysis" });
  await expect(heading).toBeVisible();
  await page.reload();
  await expect(heading).toBeVisible();
  await expect(page.getByText("Guest mode includes one free analysis.", { exact: false })).toBeVisible();

  const submit = page.getByRole("button", { name: "Analyze the gap" });
  await page.getByLabel("Job description").fill("Build accessible web applications with TypeScript.");
  await expect(submit).toBeDisabled();
  await page.locator('input[type="file"]').setInputFiles({
    name: "resume.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("%PDF-1.7"),
  });
  await expect(page.getByText("resume.pdf", { exact: true })).toBeVisible();
  await expect(submit).toBeEnabled();
  await page.getByRole("button", { name: "Remove file" }).click();
  await expect(submit).toBeDisabled();
});
