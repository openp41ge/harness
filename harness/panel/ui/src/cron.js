// A schedule's cron line in plain language, such as "0 */6 * * *" → "Every day at 00:00, 06:00,
// 12:00 and 18:00" (the user's ask, 2026-12-26). Our own, with no package: it phrases the common
// shapes, and gives null for any it can't say for sure, so the panel shows the cron line instead.

const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];
const DAYS = ["Sundays", "Mondays", "Tuesdays", "Wednesdays", "Thursdays", "Fridays", "Saturdays"];
const NAMES = {
  jan: 1, feb: 2, mar: 3, apr: 4, may: 5, jun: 6, jul: 7, aug: 8, sep: 9, oct: 10, nov: 11, dec: 12,
  sun: 0, mon: 1, tue: 2, wed: 3, thu: 4, fri: 5, sat: 6,
};
// The most times listed one by one ("at 00:00, 06:00, ..."), past which it's said another way.
const MOST_TIMES = 8;

/** A field as the numbers it allows, or "*" for any (null if it can't be read). */
function values(field, low, high) {
  if (field === "*") return "*";
  const found = new Set();
  for (const part of field.split(",")) {
    const match = /^(\*|[a-z0-9]+(?:-[a-z0-9]+)?)(?:\/(\d+))?$/i.exec(part);
    if (!match) return null;
    const step = match[2] ? Number(match[2]) : 1;
    let from = low, to = high;
    if (match[1] !== "*") {
      const [a, b] = match[1].split("-").map((v) => NAMES[v.toLowerCase()] ?? (/^\d+$/.test(v) ? Number(v) : NaN));
      from = a;
      to = b ?? (match[2] ? high : a);
    }
    if (!Number.isInteger(from) || !Number.isInteger(to) || step < 1 || from < low || to > high || from > to) return null;
    for (let v = from; v <= to; v += step) found.add(v);
  }
  return [...found].sort((x, y) => x - y);
}

/** "*\/n" as n, or null. */
function every(field) {
  const match = /^\*\/(\d+)$/.exec(field);
  return match ? Number(match[1]) : null;
}

function and(items) {
  return items.length < 2 ? items.join("") : `${items.slice(0, -1).join(", ")} and ${items.at(-1)}`;
}

const two = (n) => String(n).padStart(2, "0");
const ordinal = (n) => `${n}${n % 10 === 1 && n !== 11 ? "st" : n % 10 === 2 && n !== 12 ? "nd" : n % 10 === 3 && n !== 13 ? "rd" : "th"}`;

/** When in the day: "at 04:00", "every 15 minutes", or null. */
function times(minute, hour) {
  const m = values(minute, 0, 59), h = values(hour, 0, 23);
  if (!m || !h) return null;
  const n = every(minute);
  if (m === "*" && h === "*") return "every minute";
  if (n && h === "*") return `every ${n} minutes`;
  if (m === "*" || n) {
    if (h === "*") return null;
    const span = h.length === 1 ? `from ${two(h[0])}:00 to ${two(h[0])}:59` : null;
    return span ? `${m === "*" ? "every minute" : `every ${n} minutes`} ${span}` : null;
  }
  if (h === "*") return m.length === 1 ? (m[0] === 0 ? "every hour, on the hour" : `every hour at ${two(m[0])} minutes past`) : null;
  if (m.length * h.length <= MOST_TIMES) return `at ${and(h.flatMap((hh) => m.map((mm) => `${two(hh)}:${two(mm)}`)))}`;
  const nh = every(hour);
  if (nh && m.length === 1) return `every ${nh} hours, at ${two(m[0])} minutes past`;
  return null;
}

/** Which days: "every day", "on weekdays", "on the 1st of every month", or null. */
function days(dom, month, dow) {
  const d = values(dom, 1, 31), mo = values(month, 1, 12);
  let w = values(dow, 0, 7);
  if (!d || !mo || !w) return null;
  if (w !== "*") w = [...new Set(w.map((v) => v % 7))].sort((x, y) => x - y);
  const weekdays = w !== "*" && w.join() === "1,2,3,4,5";
  const weekends = w !== "*" && w.join() === "0,6";
  const onDays = w === "*" ? null : weekdays ? "on weekdays" : weekends ? "at weekends" : `on ${and(w.map((v) => DAYS[v]))}`;
  const onDates = d === "*" ? null : `on the ${and(d.map(ordinal))}`;
  const inMonths = mo === "*" ? null : `in ${and(mo.map((v) => MONTHS[v - 1]))}`;
  // (cron runs on either when both the day of the month and of the week are given)
  const which = onDates && onDays ? `${onDates}, or ${onDays}` : onDates ? `${onDates}${inMonths ? "" : " of every month"}` : onDays;
  if (!which && !inMonths) return "every day";
  return [which ?? "every day", inMonths].filter(Boolean).join(" ");
}

/** A cron line (five fields) in plain language, or null if it can't be said for sure. */
export function describeCron(cron) {
  const fields = String(cron).trim().split(/\s+/);
  if (fields.length !== 5) return null;
  const when = times(fields[0], fields[1]);
  const which = days(fields[2], fields[3], fields[4]);
  if (!when || !which) return null;
  const said = when.startsWith("every") ? (which === "every day" ? when : `${when}, ${which}`) : `${which} ${when}`;
  return said[0].toUpperCase() + said.slice(1);
}

/** A number of seconds as a short length of time: "2 hours", "90 minutes", "1 day". */
export function describeSeconds(seconds) {
  const unit = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
  if (seconds % 86400 === 0) return unit(seconds / 86400, "day");
  if (seconds % 3600 === 0) return unit(seconds / 3600, "hour");
  return unit(Math.round(seconds / 60), "minute");
}
