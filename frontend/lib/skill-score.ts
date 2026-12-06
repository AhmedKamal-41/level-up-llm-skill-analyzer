export const REQUIRED_WEIGHT = 1;
export const PREFERRED_WEIGHT = 0.5;

// Each nonempty tier gets its share of 100 points, split evenly across its skills.
export function pointsPerSkill(requiredCount: number, preferredCount: number) {
  const weight = (requiredCount ? REQUIRED_WEIGHT : 0) + (preferredCount ? PREFERRED_WEIGHT : 0);
  return {
    required: requiredCount ? 100 * REQUIRED_WEIGHT / (weight * requiredCount) : 0,
    preferred: preferredCount ? 100 * PREFERRED_WEIGHT / (weight * preferredCount) : 0,
  };
}
