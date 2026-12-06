import { expect, test, type Locator } from "@playwright/test";

async function bounds(control: Locator) {
  await expect(control).toBeVisible();
  return control.evaluate((element) => {
    const { x, y, right, bottom } = element.getBoundingClientRect();
    return { x, y, right, bottom };
  });
}

async function expectAligned(upload: Locator, description: Locator) {
  const [left, right] = await Promise.all([bounds(upload), bounds(description)]);
  expect(left.right).toBeLessThan(right.x);
  expect(Math.abs(left.y - right.y)).toBeLessThanOrEqual(1);
  expect(Math.abs(left.bottom - right.bottom)).toBeLessThanOrEqual(1);
}

for (const mode of ["guest", "signed-in"]) {
  test(`analysis input borders align on desktop and stack on mobile for ${mode}`, async ({ page }) => {
    await page.route("/api/me", (route) => route.fulfill(mode === "guest"
      ? { status: 401 }
      : { json: { id: "test-user", name: "Tester", target_experience: "junior" } }));
    await page.route("/api/guest/session", (route) => route.fulfill({
      json: { established: true, trial_available: true, run_id: null },
    }));
    await page.setViewportSize({ width: 1280, height: 900 });
    await page.goto("/analyze");

    const upload = page.getByRole("button", { name: /Drop your resume here/i });
    const description = page.getByRole("textbox", { name: "Job description" });
    await expectAligned(upload, description);
    await page.locator('input[type="file"]').setInputFiles({
      name: "resume.pdf", mimeType: "application/pdf", buffer: Buffer.from("%PDF-1.7"),
    });
    const selected = page.getByRole("group", { name: "Selected resume" });
    await expectAligned(selected, description);
    const before = await bounds(description);
    await page.mouse.move(before.right - 4, before.bottom - 4);
    await page.mouse.down();
    await page.mouse.move(before.right - 4, before.bottom + 70, { steps: 4 });
    await page.mouse.up();
    expect((await bounds(description)).bottom).toBeGreaterThan(before.bottom + 40);
    await expectAligned(selected, description);

    await page.setViewportSize({ width: 390, height: 844 });
    const [resume, text] = await Promise.all([bounds(selected), bounds(description)]);
    expect(resume.bottom).toBeLessThan(text.y);
    expect(Math.abs(resume.x - text.x)).toBeLessThanOrEqual(1);
    expect(Math.abs(resume.right - text.right)).toBeLessThanOrEqual(1);
    expect(text.right).toBeLessThanOrEqual(390);
  });
}
