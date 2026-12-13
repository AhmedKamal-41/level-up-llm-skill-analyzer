import { expect, test } from "@playwright/test";

test("a signed-in user can open the employer posting for each job match", async ({ page, context }) => {
  await page.route("/api/me", (route) => route.fulfill({
    json: { id: "user-1", email: "tester@example.com", name: "Tester", avatar_url: null, target_experience: "junior" },
  }));

  const separator = String.fromCodePoint(0x2014);
  const entity = (name: string) => `&${name};`;
  const postings = [
    { id: "1", company: "Acme", url: `https://jobs.example.org/engineering${encodeURIComponent(separator)}platform` },
    { id: "2", company: "Zen", url: "https://careers.example.org/apply?gh_jid=456" },
  ];
  const jobs = [...postings, { id: "3", company: "Other", url: "" }];
  await page.route((url) => url.pathname === "/api/jobs", (route) => route.fulfill({
    json: jobs.map((job) => ({
      ...job,
      title: `Software Engineer ${separator} Platform ${entity("#8212")} Remote`,
      location: `Queens ${entity("mdash")} NY`,
      posted_at: "2026-02-01",
      first_published_at: "2026-02-01T12:00:00Z",
      experience_level: "junior",
      overlap: 0,
      matched_skills: [],
      missing_skills: [],
    })),
  }));
  for (const posting of postings) {
    await context.route(posting.url, (route) => route.fulfill({ body: posting.company }));
  }

  await page.goto("/jobs");
  await expect(page.getByText(/Queens · NY/).first()).toBeVisible();
  for (const [index, { company, url }] of postings.entries()) {
    const link = page.getByRole("link", {
      name: `View posting for Software Engineer · Platform · Remote at ${company} (opens in a new tab)`,
    });
    await expect(link).toHaveAttribute("href", url);
    const opened = page.waitForEvent("popup");
    if (index === 0) {
      await link.click();
    } else {
      await link.press("Enter");
    }
    const postingPage = await opened;
    await expect(postingPage).toHaveURL(url);
    await postingPage.close();
  }
  await expect(page).toHaveURL(/\/jobs$/);
  await expect(page.getByText("Posting link unavailable")).toBeVisible();
});
