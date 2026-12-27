// When a set's token expires, said as the panel shows it (the user's choice, 2026-12-27: tokens last
// up to a year, as GitLab's). `at` and `now` are seconds.
export const LIFETIMES = [[7, "7 days"], [30, "30 days"], [60, "60 days"], [90, "90 days"], [180, "180 days"], [365, "A year"]];
export const DEFAULT_DAYS = 30;

export function expirySays(at, now = Date.now() / 1000) {
  const left = at - now;
  if (left <= 0) return "Expired";
  const days = Math.floor(left / 86400);
  if (days >= 2) return `In ${days} days`;
  if (days === 1) return "Tomorrow";
  const hours = Math.floor(left / 3600);
  return hours >= 1 ? `In ${hours} hour${hours === 1 ? "" : "s"}` : "Within the hour";
}
