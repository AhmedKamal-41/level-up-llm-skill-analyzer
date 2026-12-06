import { expect, test, type Page } from "@playwright/test";

const python = { id: "python", display_name: "Python", category: "language" };
const docker = { id: "docker", display_name: "Docker", category: "devops" };
const postgres = { id: "postgresql", display_name: "PostgreSQL", category: "database" };
const bash = { id: "bash", display_name: "Bash", category: "language" };
const latest = "5158c46c-9a01-4ea0-9825-7273309ac001";
const course = "5243a6c9-0d20-4d4d-9673-fe31a9ccb643";
const detail = {
  id: latest, jd_text: "Platform Engineer\nSupport Python services and containers.",
  created_at: "2026-04-07", fit_score: 22,
  score_breakdown: {
    overall_percent: 22.2,
    required: { matched_skills: [python], missing_skills: [docker, bash] },
    preferred: { matched_skills: [], missing_skills: [postgres] },
  },
  matched_skills: [python], missing_skills: [docker, bash, postgres],
  courses: [{
    course_id: course, rank: 1, title: "Container Workflows", provider: "Coursera",
    description: "Run services in containers.", url: "https://example.org/course",
    skills_covered: [docker],
  }],
  project_one_md: "", project_two_md: "",
};
const recent = Array.from({ length: 7 }, (_, index) => ({
  id: index === 0 ? latest : `5158c46c-9a01-4ea0-9825-7273309ac00${index + 1}`,
  title: index === 0 ? "Platform Engineer" : `Developer ${index}`,
  fit_score: index === 0 ? 22 : 42 + index,
  created_at: `2026-04-0${7 - index}T12:00:00Z`,
}));

async function signIn(page: Page, skills: (typeof python)[]) {
  await page.route("/api/me", (route) => route.fulfill({
    json: { id: "user-1", email: "tester@example.com", name: "Tester", target_experience: "junior" },
  }));
  const byCategory: Record<string, string[]> = {};
  for (const skill of skills) (byCategory[skill.category] ??= []).push(skill.id);
  await page.route("/api/dashboard", (route) => route.fulfill({
    json: {
      last_updated_from: null, last_updated_at: skills.length ? "2026-04-08" : null,
      skills_by_category: byCategory,
      skill_names: Object.fromEntries(skills.map((skill) => [skill.id, skill.display_name])),
    },
  }));
}

test("dashboard shows account-wide totals, saved role coverage, and the linked course", async ({ page }) => {
  await signIn(page, [python, docker]);
  await page.route("/api/dashboard/insights", (route) => route.fulfill({
    json: { saved_plan_count: 12, recent_plans: recent },
  }));
  await page.route(`/api/plans/${latest}`, (route) => route.fulfill({ json: detail }));
  await page.goto("/dashboard");

  const main = page.getByRole("main");
  await expect(main.getByRole("heading", { level: 1, name: "Dashboard" })).toBeVisible();
  await expect(main.getByText("Saved plans", { exact: true }).locator("..").getByRole("definition")).toHaveText("12");
  await expect(main.getByText("Skill categories", { exact: true }).locator("..").getByRole("definition")).toHaveText("2");
  const snapshot = main.getByRole("region", { name: "Latest saved analysis" });
  await expect(snapshot.getByRole("heading", { name: "Platform Engineer" })).toBeVisible();
  await expect(snapshot.getByText("Required skills", { exact: true })).toBeVisible();
  await expect(snapshot.getByText("Preferred skills", { exact: true })).toBeVisible();
  await expect(snapshot.getByText("Priority gaps", { exact: true })).toBeVisible();
  await expect(snapshot.getByText("22.2%", { exact: true })).toBeVisible();
  const gaps = snapshot.getByRole("list", { name: "Priority gaps" }).getByRole("listitem");
  await expect(gaps).toHaveText([/PostgreSQL.*33\.3/, /Docker.*22\.2/, /Bash.*22\.2/]);
  await snapshot.getByText("Required skills", { exact: true }).click();
  const breakdown = snapshot.getByRole("list", { name: "Required skills breakdown" });
  await expect(breakdown.getByRole("listitem")).toHaveText(["Matched Python", "Missing Docker", "Missing Bash"]);
  await expect(snapshot.getByRole("link", { name: /Container Workflows/ })).toHaveAttribute("href", `/plans/${latest}#course-${course}`);
  await expect(snapshot.getByRole("link", { name: /Open report/ })).toHaveAttribute("href", `/plans/${latest}`);
  const history = main.getByRole("region", { name: "Fit history" }).getByRole("listitem");
  await expect(history).toHaveCount(7);
  await expect(history.first().getByRole("link")).toHaveAttribute("href", `/plans/${latest}`);
  const inventory = main.getByRole("region", { name: "Skill inventory" });
  await expect(inventory.getByRole("button", { name: "Remove Docker from profile" })).toBeVisible();
  await page.setViewportSize({ width: 320, height: 740 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  await snapshot.getByRole("link", { name: /Container Workflows/ }).click();
  await expect(page).toHaveURL(new RegExp(`/plans/${latest}#course-${course}$`));
  await expect(page.locator(`#course-${course}`)).toBeInViewport();
});

test("empty dashboard on a phone offers the first analysis without requesting a report", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 740 });
  await signIn(page, []);
  await page.route("/api/dashboard/insights", (route) => route.fulfill({
    json: { saved_plan_count: 0, recent_plans: [] },
  }));
  const details: string[] = [];
  await page.route("**/api/plans/**", (route) => {
    details.push(route.request().url());
    return route.fulfill({ status: 404 });
  });
  await page.goto("/dashboard");

  const main = page.getByRole("main");
  await expect(main.getByText("Analyze your first role", { exact: true })).toBeVisible();
  await expect(main.getByRole("searchbox", { name: "Find a skill" })).toBeVisible();
  await expect(main.getByText("Profile skills", { exact: true }).locator("..").getByRole("definition")).toHaveText("0");
  await expect(main.getByText("Saved plans", { exact: true }).locator("..").getByRole("definition")).toHaveText("0");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  expect(details).toEqual([]);
});

test("an insights failure keeps profile edits available and a retry restores a zero-score report", async ({ page }) => {
  await signIn(page, [python]);
  let recovered = false;
  await page.route("/api/dashboard/insights", (route) => route.fulfill(recovered
    ? { json: { saved_plan_count: 1, recent_plans: [{ ...recent[0], fit_score: 0 }] } }
    : { status: 503 }));
  await page.route(`/api/plans/${latest}`, (route) => route.fulfill({
    json: { ...detail, fit_score: 0, score_breakdown: null, matched_skills: [], missing_skills: [docker], courses: [] },
  }));
  await page.goto("/dashboard");

  await expect(page.getByRole("button", { name: "Remove Python from profile" })).toBeEnabled();
  const retry = page.getByRole("button", { name: /retry|try again/i }).first();
  await expect(retry).toBeVisible();
  recovered = true;
  await retry.click();

  const snapshot = page.getByRole("region", { name: "Latest saved analysis" });
  await expect(snapshot.getByRole("heading", { name: "Platform Engineer" })).toBeVisible();
  await expect(snapshot).toContainText("0%");
  await expect(snapshot.getByText("Job skills", { exact: true })).toBeVisible();
  await expect(snapshot.getByRole("list", { name: "Priority gaps" })).toContainText(/Docker.*100/);
});
