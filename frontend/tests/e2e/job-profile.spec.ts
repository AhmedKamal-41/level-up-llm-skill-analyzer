import { expect, test, type BrowserContext } from "@playwright/test";

const python = { id: "python", display_name: "Python", category: "language" };
const sql = { id: "sql", display_name: "SQL", category: "language" };

async function mockProfile(context: BrowserContext, initialTarget: string | null, sharedSql = false) {
  const user = {
    id: "user-1", email: "tester@example.com", name: "Tester", avatar_url: null,
    target_experience: initialTarget,
  };
  const skills = new Set(["python"]);
  const sorts: string[] = [];
  await context.addCookies([{ name: "csrf_token", value: "test-csrf", url: "http://127.0.0.1:3100" }]);
  await context.route("/api/me", (route) => route.fulfill({ json: user }));
  await context.route("/api/me/target-experience", async (route) => {
    expect(route.request().method()).toBe("PATCH");
    expect(await route.request().headerValue("X-CSRF-Token")).toBe("test-csrf");
    user.target_experience = route.request().postDataJSON().target_experience;
    await route.fulfill({ json: user });
  });
  await context.route("/api/dashboard/insights", (route) => route.fulfill({
    json: { saved_plan_count: 0, recent_plans: [] },
  }));
  await context.route("/api/dashboard", async (route) => {
    if (route.request().method() === "PATCH") {
      expect(await route.request().headerValue("X-CSRF-Token")).toBe("test-csrf");
      const changes: { add?: string[]; remove?: string[] } = route.request().postDataJSON();
      for (const id of changes.add ?? []) skills.add(id);
      for (const id of changes.remove ?? []) skills.delete(id);
    }
    await route.fulfill({
      json: {
        last_updated_from: null, last_updated_at: null, skills_by_category: { language: [...skills] },
        skill_names: { python: "Python", sql: "SQL" },
      },
    });
  });
  await context.route((url) => url.pathname === "/api/dashboard/skills", (route) => {
    const query = new URL(route.request().url()).searchParams.get("q")?.toLowerCase();
    return route.fulfill({ json: [python, sql].filter((skill) => query && skill.id.includes(query)) });
  });
  await context.route((url) => url.pathname === "/api/jobs", (route) => {
    const sort = new URL(route.request().url()).searchParams.get("sort") ?? "match";
    sorts.push(sort);
    const jobs = [
      { title: "Junior API Developer", date: "2026-02-01", skills: sharedSql ? [python, sql] : [python] },
      { title: "Junior Data Developer", date: "2026-02-02", skills: [sql] },
    ].map(({ title, date, skills: jobSkills }) => ({
      id: jobSkills[0].id, company: "Acme", title, location: "New York", url: `https://jobs.example.org/${jobSkills[0].id}`,
      posted_at: date, first_published_at: `${date}T12:00:00Z`, experience_level: "junior",
      overlap: jobSkills.filter((skill) => skills.has(skill.id)).length,
      matched_skills: jobSkills.filter((skill) => skills.has(skill.id)),
      missing_skills: jobSkills.filter((skill) => !skills.has(skill.id)),
    }));
    const coverage = (job: typeof jobs[number]) => {
      const total = job.matched_skills.length + job.missing_skills.length;
      return total ? job.overlap / total : 0;
    };
    jobs.sort((a, b) => {
      if (sort === "match") {
        const bySkill = coverage(b) - coverage(a) || b.overlap - a.overlap;
        if (bySkill) return bySkill;
      }
      return b.first_published_at.localeCompare(a.first_published_at);
    });
    return route.fulfill({ json: user.target_experience === "junior" ? jobs : [] });
  });
  return { skills, sorts };
}

test("an incomplete account chooses a target, then can sort its matches by opening date", async ({ page, context }) => {
  const profile = await mockProfile(context, null);
  await page.goto("/jobs");
  const target = page.getByRole("combobox", { name: "Target experience" });
  await expect(target).toBeVisible();
  expect(profile.sorts).toEqual([]);
  await target.selectOption("junior");

  const titles = page.getByRole("heading", { name: /^Junior (API|Data) Developer$/ });
  await expect(titles).toHaveText(["Junior API Developer", "Junior Data Developer"]);
  await page.getByRole("combobox", { name: "Sort jobs by" }).selectOption("newest");
  await expect(titles).toHaveText(["Junior Data Developer", "Junior API Developer"]);
  expect(profile.sorts).toContain("newest");
  await page.reload();
  await expect(target).toHaveValue("junior");
});

test("skill changes persist and update already-open jobs and dashboard tabs in both directions", async ({ page, context }) => {
  const profile = await mockProfile(context, "junior");
  await page.goto("/jobs");
  const addJobSkill = page.getByRole("button", { name: "Add SQL to your profile" });
  const removeJobSkill = page.getByRole("button", { name: "Remove SQL from your profile" });
  await expect(addJobSkill).toBeVisible();
  await expect(page.getByRole("searchbox")).toHaveCount(0);

  const dashboard = await context.newPage();
  await dashboard.goto("/dashboard");
  await expect(dashboard.getByRole("button", { name: "Remove Python from profile" })).toBeVisible();
  const removeDashboardSkill = dashboard.getByRole("button", { name: "Remove SQL from profile" });
  const skillTotal = dashboard.getByRole("main").getByText("Profile skills", { exact: true }).locator("..").getByRole("definition");
  await expect(skillTotal).toHaveText("1");

  await addJobSkill.click();
  await expect(removeDashboardSkill).toBeVisible();
  await expect(skillTotal).toHaveText("2");
  expect(profile.skills.has("sql")).toBe(true);
  // Reordering this tie by opening date would move the card under the user.
  const titles = page.getByRole("heading", { name: /^Junior (API|Data) Developer$/ });
  await expect(titles).toHaveText(["Junior API Developer", "Junior Data Developer"]);
  await removeDashboardSkill.click();
  await expect(addJobSkill).toBeVisible();
  expect(profile.skills.has("sql")).toBe(false);

  await dashboard.getByRole("searchbox", { name: "Find a skill" }).fill("SQL");
  await dashboard.getByRole("button", { name: "Add SQL to profile" }).click();
  await expect(removeJobSkill).toBeVisible();
  await removeJobSkill.click();
  await expect(removeDashboardSkill).toHaveCount(0);
  await expect(skillTotal).toHaveText("1");
  await page.reload();
  await expect(addJobSkill).toBeVisible();
  expect(profile.skills.has("sql")).toBe(false);
});

test("changing a chip updates every affected card immediately and rolls back a failed save", async ({ page, context }) => {
  const profile = await mockProfile(context, "junior", true);
  let respondToPatch!: () => void;
  const holdPatch = new Promise<void>((resolve) => { respondToPatch = resolve; });
  await page.route("/api/dashboard", async (route) => {
    if (route.request().method() !== "PATCH") return route.fallback();
    await holdPatch;
    await route.fulfill({ status: 503, json: {} });
  });

  await page.goto("/jobs");
  const missing = page.getByRole("button", { name: "Add SQL to your profile" });
  const matched = page.getByRole("button", { name: "Remove SQL from your profile" });
  await expect(missing).toHaveCount(2);
  const red = await missing.first().getByText("SQL").evaluate((el) => getComputedStyle(el).color);
  const green = await page.getByRole("button", { name: "Remove Python from your profile" })
    .getByText("Python").evaluate((el) => getComputedStyle(el).color);
  expect(red).not.toBe(green);

  const request = page.waitForRequest((r) => r.method() === "PATCH" && r.url().endsWith("/api/dashboard"));
  await missing.last().click();
  try {
    expect((await request).postDataJSON()).toEqual({ add: ["sql"] });
    await expect(matched).toHaveCount(2);
    await expect(matched.last().getByText("SQL")).toHaveCSS("color", green);
    await expect(page.getByText("Skill overlap: 2 of 2 matched (100%)")).toBeVisible();
    await expect(page.getByText("Skill overlap: 1 of 1 matched (100%)")).toBeVisible();
  } finally {
    respondToPatch();
  }

  const error = page.getByRole("region", { name: "Job matches" }).getByRole("alert");
  await expect(error).toHaveText("Couldn’t update SQL. Please try again.");
  await expect(missing).toHaveCount(2);
  await expect(missing.last().getByText("SQL")).toHaveCSS("color", red);
  await expect(page.getByText("Skill overlap: 1 of 2 matched (50%)")).toBeVisible();
  await expect(page.getByText("Skill overlap: 0 of 1 matched (0%)")).toBeVisible();
  expect(profile.skills.has("sql")).toBe(false);
});
