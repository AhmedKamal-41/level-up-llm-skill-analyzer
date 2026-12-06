import { expect, test, type BrowserContext } from "@playwright/test";

const python = { id: "python", display_name: "Python", category: "language" };
const sql = { id: "sql", display_name: "SQL", category: "language" };

async function mockProfile(context: BrowserContext, initialTarget: string | null) {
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
      { title: "Junior API Developer", date: "2026-02-01", skill: python },
      { title: "Junior Data Developer", date: "2026-02-02", skill: sql },
    ].map(({ title, date, skill }) => ({
      id: skill.id, company: "Acme", title, location: "New York", url: `https://jobs.example.org/${skill.id}`,
      posted_at: date, first_published_at: `${date}T12:00:00Z`, experience_level: "junior",
      overlap: Number(skills.has(skill.id)), matched_skills: skills.has(skill.id) ? [skill] : [],
      missing_skills: skills.has(skill.id) ? [] : [skill],
    }));
    jobs.sort((a, b) => (sort === "match" ? b.overlap - a.overlap : 0)
      || b.first_published_at.localeCompare(a.first_published_at));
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

  const dashboard = await context.newPage();
  await dashboard.goto("/dashboard");
  await expect(dashboard.getByRole("button", { name: "Remove Python from profile" })).toBeVisible();
  const removeDashboardSkill = dashboard.getByRole("button", { name: "Remove SQL from profile" });

  await addJobSkill.click();
  await expect(removeDashboardSkill).toBeVisible();
  expect(profile.skills.has("sql")).toBe(true);
  await removeDashboardSkill.click();
  await expect(addJobSkill).toBeVisible();
  expect(profile.skills.has("sql")).toBe(false);

  await dashboard.getByRole("searchbox", { name: "Find a skill" }).fill("SQL");
  await dashboard.getByRole("button", { name: "Add SQL to profile" }).click();
  await expect(removeJobSkill).toBeVisible();
  await removeJobSkill.click();
  await expect(removeDashboardSkill).toHaveCount(0);
  await page.reload();
  await expect(addJobSkill).toBeVisible();
  expect(profile.skills.has("sql")).toBe(false);
});
