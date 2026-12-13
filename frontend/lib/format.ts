const MONTHS = [
  "January",
  "February",
  "March",
  "April",
  "May",
  "June",
  "July",
  "August",
  "September",
  "October",
  "November",
  "December",
];

/**
 * Format an ISO date string (yyyy-mm-dd) as "Month D, YYYY" (e.g. "May 2, 2026").
 *
 * Manual format avoids SSR/locale hydration mismatches that come with
 * `toLocaleDateString`.
 */
export function formatDate(iso: string): string {
  const [y, m, d] = iso.split("-").map(Number);
  return `${MONTHS[m - 1]} ${d}, ${y}`;
}

const providerNames: Record<string, string> = {
  deeplearning_ai: "DeepLearning.AI",
  coursera: "Coursera",
  udemy: "Udemy",
};

export function courseProviderName(provider: string): string {
  return providerNames[provider] ?? provider;
}

// Some older feeds contain HTML character references in otherwise plain text.
const emDash = new RegExp(`[ \\t]*(?:${String.fromCodePoint(0x2014)}|&(?:mdash|#0*8212|#x0*2014);)[ \\t]*`, "gi");

/** Format role and company labels from external postings or pasted descriptions. */
export function formatRoleLabel(value: string): string {
  return value.replace(emDash, " · ");
}

export function formatProjectText(value: string): string {
  return value.replace(emDash, ", ");
}
