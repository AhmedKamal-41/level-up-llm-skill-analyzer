import { expect, test, type Locator } from "@playwright/test";

const sections = [
  ["Product", "product"],
  ["How it works", "how-it-works"],
  ["Skill scoring", "skill-scoring"],
  ["FAQ", "faq"],
] as const;

async function bounds(link: Locator) {
  await expect(link).toBeVisible();
  return link.evaluate((element) => {
    const { left, top, right, bottom } = element.getBoundingClientRect();
    return { left, top, right, bottom };
  });
}

test("visitors can navigate to every section and sign in from the right side of the header", async ({ page, request }) => {
  await page.route("/api/me", (route) => route.fulfill({ status: 401 }));
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/about");

  const header = page.getByRole("banner");
  const nav = header.getByRole("navigation");
  const signIn = header.getByRole("link", { name: "Sign in", exact: true });
  const tryAnalysis = header.locator('a[href="/start"]');
  await expect(signIn).toHaveAttribute("href", "/signin");
  await expect(tryAnalysis).toHaveAccessibleName("Try the analysis");
  await expect(nav.getByRole("link")).toHaveCount(sections.length);
  expect((await bounds(nav)).right).toBeLessThanOrEqual((await bounds(signIn)).left);
  expect((await bounds(signIn)).right).toBeLessThanOrEqual((await bounds(tryAnalysis)).left);
  await expect(page.getByRole("link", { name: "Pricing", exact: true })).toHaveCount(0);

  for (const [label, id] of sections) {
    const link = nav.getByRole("link", { name: label, exact: true });
    await expect(link).toHaveAttribute("href", `/#${id}`);
    await link.click();
    await expect(page).toHaveURL(new RegExp(`/#${id}$`));
    await expect(page.locator(`section[id="${id}"]`)).toBeInViewport();
  }
  await signIn.click();
  await expect(page).toHaveURL(/\/signin$/);

  const legacyPricing = await request.get("/pricing", { maxRedirects: 0 });
  expect(legacyPricing.status()).toBe(308);
  expect(legacyPricing.headers().location).toBe("/");
  await page.goto("/pricing");
  await expect(page).toHaveURL(/\/$/);
  await tryAnalysis.click();
  await expect(page).toHaveURL(/\/start$/);
});

test("navigation and account actions fit a 320px phone for guests and signed-in visitors", async ({ page }) => {
  let authenticated = false;
  await page.route("/api/me", (route) => route.fulfill(authenticated
    ? { json: { id: "user-1", email: "test@example.com", name: "Tester", target_experience: null } }
    : { status: 401 }));
  await page.setViewportSize({ width: 320, height: 700 });
  const header = page.getByRole("banner");
  const nav = header.getByRole("navigation");
  const start = header.locator('a[href="/start"]');
  for (const signedIn of [false, true]) {
    authenticated = signedIn;
    await page.goto("/");
    const account = header.getByRole("link", { name: signedIn ? "Dashboard" : "Sign in", exact: true });
    await expect(account).toHaveAttribute("href", signedIn ? "/dashboard" : "/signin");

    const [brand, action, cta] = await Promise.all([
      bounds(header.locator('a[href="/"]')), bounds(account), bounds(start),
    ]);
    expect(brand.left).toBeGreaterThanOrEqual(0);
    expect(brand.right).toBeLessThanOrEqual(action.left + 1);
    expect(action.right).toBeLessThanOrEqual(cta.left + 1);
    expect(cta.right).toBeLessThanOrEqual(320);
    let previousRight = 0;
    for (const [label] of sections) {
      const rect = await bounds(nav.getByRole("link", { name: label, exact: true }));
      expect(rect.left).toBeGreaterThanOrEqual(previousRight - 1);
      expect(rect.right).toBeLessThanOrEqual(320);
      expect(rect.top).toBeGreaterThanOrEqual(Math.max(brand.bottom, action.bottom, cta.bottom) - 1);
      previousRight = rect.right;
    }
  }
});
