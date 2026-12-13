import { expect, test } from "@playwright/test";

test("saved plans can be filtered and date-sorted across pages", async ({ page }) => {
  const separator = String.fromCodePoint(0x2014);
  const plans = Array.from({ length: 33 }, (_, i) => ({
    id: String(i + 1),
    jd_text: i === 0 ? `Warehouse Engineer ${separator} Data\nPython` : i === 1 ? "Warehouse Analyst\nSQL" : `Engineer ${i + 1}`,
    created_at: new Date(Date.UTC(2026, 0, i + 1)).toISOString().slice(0, 10),
    fit_score: i === 0 ? 92 : 60,
    matched_count: 3,
    missing_count: 1,
  }));
  await page.route("/api/me", (route) => route.fulfill({
    json: { id: "user-1", name: "Tester", email: "tester@example.com", target_experience: "junior" },
  }));
  await page.route((url) => url.pathname === "/api/plans", (route) => {
    const query = new URL(route.request().url()).searchParams;
    const keyword = (query.get("q") ?? "").toLowerCase();
    const matching = plans.filter((plan) => plan.jd_text.toLowerCase().includes(keyword)
      && plan.fit_score >= Number(query.get("min_fit") ?? 0));
    if (query.get("sort") !== "oldest") matching.reverse();
    const offset = Number(query.get("offset") ?? 0);
    const limit = Number(query.get("limit") ?? 30);
    return route.fulfill({ json: matching.slice(offset, offset + limit) });
  });

  await page.goto("/saved");
  const rows = page.locator('a[href^="/plans/"]');
  const next = page.getByRole("button", { name: /^Next/ });
  const sort = page.getByRole("combobox", { name: "Sort by date" });
  await expect(rows).toHaveCount(30);
  await expect(rows.first()).toHaveAttribute("href", "/plans/33");
  await next.click();
  await expect(rows).toHaveCount(3);
  await expect(rows.last()).toHaveAttribute("href", "/plans/1");

  await sort.selectOption({ label: "Oldest first" });
  await expect(rows).toHaveCount(30);
  await expect(rows.first()).toHaveAttribute("href", "/plans/1");
  const filter = page.getByRole("button", { name: /^Filter\b/ });
  const keyword = page.getByLabel("Job description keyword");
  const minimum = page.getByLabel("Minimum fit score (%)");
  const apply = page.getByRole("button", { name: "Apply filters" });
  await filter.click();
  await keyword.fill("WAREHOUSE");
  await minimum.fill("80");
  await apply.click();
  await expect(rows).toHaveCount(1);
  await expect(rows.first()).toContainText("Warehouse Engineer · Data");

  await filter.click();
  await keyword.fill("no such posting");
  await apply.click();
  await expect(rows).toHaveCount(0);
  await expect(page.getByText("No saved plans match your filters.")).toBeVisible();
  await page.getByRole("button", { name: "Clear filters", exact: true }).click();
  await expect(rows).toHaveCount(30);
  await expect(rows.first()).toHaveAttribute("href", "/plans/1");
  await sort.selectOption({ label: "Newest first" });
  await expect(rows.first()).toHaveAttribute("href", "/plans/33");
});

test("project prose and link labels use readable separators while URLs and code remain exact", async ({ page, context }) => {
  const separator = String.fromCodePoint(0x2014);
  const url = `https://resources.example.org/learn${encodeURIComponent(separator)}practice`;
  const token = `query${separator}plan`;
  const project = [
    "## Data project",
    `Start with **Python** ${separator} a scripting language. Read the [reference ${separator} a quick introduction](${url}) before trying \`${token}\`.`,
    ["```text", token, "```"].join("\n"),
  ].join("\n\n");
  await page.route("/api/me", route => route.fulfill({
    json: { id: "1", email: "tester@example.com", name: "Tester", target_experience: "junior" },
  }));
  await page.route("/api/plans/demo", route => route.fulfill({
    json: {
      id: "demo", created_at: "2026-01-01", jd_text: "", fit_score: 0,
      matched_skills: [], missing_skills: [], courses: [], project_one_md: project, project_two_md: "",
    },
  }));
  await context.route(url, route => route.fulfill({ body: "Resource" }));
  await page.goto("/plans/demo");
  const card = page.locator("#showcase-project");
  await expect(card).toContainText("Start with Python, a scripting language. Read the reference, a quick introduction before trying");
  await expect(card.locator("p code")).toHaveText(token);
  await expect(card.locator("pre code")).toHaveText(token);
  const link = card.getByRole("link", { name: "reference, a quick introduction" });
  await expect(link).toHaveAttribute("href", url);
  const opened = page.waitForEvent("popup");
  await link.click();
  const resource = await opened;
  await expect(resource).toHaveURL(url);
  await resource.close();
});
