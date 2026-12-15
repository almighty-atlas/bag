import { useEffect, useState } from "preact/hooks";

import { api, type OnThisDay, type Timeline } from "./api";
import { FEED, href } from "./app";
import { ItemRow } from "./item-row";
import { timeZone } from "./search-tools";

const MONTHS = [
  "Januar",
  "Februar",
  "März",
  "April",
  "Mai",
  "Juni",
  "Juli",
  "August",
  "September",
  "Oktober",
  "November",
  "Dezember",
];
const WEEKDAYS = ["Mo", "", "Mi", "", "Fr", "", ""];

/** `YYYY-MM-DD` of a local date. */
export function isoDay(day: Date): string {
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${day.getFullYear()}-${pad(day.getMonth() + 1)}-${pad(day.getDate())}`;
}

/** Every day of `year` in order, as local dates. */
export function daysOf(year: number): Date[] {
  const days: Date[] = [];
  for (let day = new Date(year, 0, 1); day.getFullYear() === year; day = new Date(year, day.getMonth(), day.getDate() + 1)) {
    days.push(day);
  }
  return days;
}

/** Shade 0 (nothing) to 4 (the busiest days), relative to the busiest day of the year. */
export function level(count: number, max: number): number {
  if (count <= 0 || max <= 0) return 0;
  return Math.min(4, Math.ceil((count / max) * 4));
}

const entries = (count: number) => (count === 1 ? "1 Eintrag" : `${count} Einträge`);
const dayLabel = (day: Date) => `${day.getDate()}. ${MONTHS[day.getMonth()]} ${day.getFullYear()}`;
/** The feed filtered to a day or month, through the search language (ADR-0038). */
const periodHref = (period: string) => href({ ...FEED, query: `am:${period}` });

function Heatmap({ timeline }: { timeline: Timeline }) {
  const counts = new Map(timeline.days.map((day) => [day.date, day.count]));
  const max = Math.max(0, ...timeline.days.map((day) => day.count));
  const days = daysOf(timeline.year);
  // Weeks run Monday to Sunday; the first column starts with empty cells before 1 January.
  const lead = (days[0]!.getDay() + 6) % 7;
  return (
    <div class="heatmap-scroll">
      <div class="heatmap" role="group" aria-label={`Einträge pro Tag ${timeline.year}`}>
        {WEEKDAYS.map((name, index) => (
          <span class="weekday" aria-hidden="true" key={`w${index}`} style={{ gridRow: index + 1, gridColumn: 1 }}>
            {name}
          </span>
        ))}
        {days.map((day, index) => {
          const position = lead + index;
          const style = { gridRow: (position % 7) + 1, gridColumn: Math.floor(position / 7) + 2 };
          const date = isoDay(day);
          const count = counts.get(date) ?? 0;
          if (count === 0) return <span class="day level-0" style={style} key={date} aria-hidden="true" />;
          const label = `${dayLabel(day)}: ${entries(count)}`;
          return (
            <a class={`day level-${level(count, max)}`} style={style} key={date} href={periodHref(date)} title={label} aria-label={label} />
          );
        })}
      </div>
    </div>
  );
}

function Months({ timeline }: { timeline: Timeline }) {
  const perMonth = new Array<number>(12).fill(0);
  for (const day of timeline.days) perMonth[Number(day.date.slice(5, 7)) - 1]! += day.count;
  return (
    <ul class="months" aria-label={`Monate ${timeline.year}`}>
      {MONTHS.map((name, index) => {
        const count = perMonth[index]!;
        const period = `${timeline.year}-${String(index + 1).padStart(2, "0")}`;
        return (
          <li key={name}>
            {count > 0 ? <a href={periodHref(period)}>{name}</a> : <span class="muted">{name}</span>}{" "}
            <span class="count">{count}</span>
          </li>
        );
      })}
    </ul>
  );
}

function ago(years: number): string {
  return years === 1 ? "Heute vor einem Jahr" : `Heute vor ${years} Jahren`;
}

function ThisDay({ found }: { found: OnThisDay }) {
  const thisYear = Number(found.date.slice(0, 4));
  return (
    <section class="card on-this-day" aria-label="Heute vor einem Jahr">
      <h2>An diesem Tag</h2>
      {found.years.length === 0 && <p class="hint">An diesem Tag hast du in früheren Jahren nichts eingesteckt.</p>}
      {found.years.map((year) => (
        <div key={year.year}>
          <h3>
            {ago(thisYear - year.year)} <span class="muted">({new Date(`${year.date}T12:00:00`).toLocaleDateString()})</span>
          </h3>
          <ul class="items">
            {year.items.map((item) => (
              <ItemRow key={item.id} row={item} route={FEED} trashed={false} />
            ))}
          </ul>
          {year.more && <a href={periodHref(year.date)}>Alles von diesem Tag</a>}
        </div>
      ))}
    </section>
  );
}

/** "When did I put what in?": a year of days as a heatmap, months, and this day in earlier years. */
export function TimelinePage({ year }: { year: number | null }) {
  const [timeline, setTimeline] = useState<Timeline | null>(null);
  const [thisDay, setThisDay] = useState<OnThisDay | null>(null);
  const [error, setError] = useState<string | null>(null);
  const zone = timeZone();
  const zoneParams: Record<string, string> = zone ? { tz: zone } : {};

  useEffect(() => {
    let current = true;
    setError(null);
    api
      .timeline({ ...zoneParams, ...(year ? { year: String(year) } : {}) })
      .then((result) => current && setTimeline(result))
      .catch(() => current && setError("Der Zeitstrahl konnte nicht geladen werden."));
    return () => {
      current = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [year]);

  useEffect(() => {
    api
      .onThisDay(zoneParams)
      .then(setThisDay)
      .catch(() => setThisDay(null));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const shown = timeline?.year ?? year;
  const total = timeline?.days.reduce((sum, day) => sum + day.count, 0) ?? 0;
  const years = timeline?.years.map((entry) => entry.year) ?? [];
  const yearLink = (target: number) => href({ name: "timeline", year: target });
  return (
    <>
      <h1>Zeitstrahl</h1>
      {thisDay && <ThisDay found={thisDay} />}
      {error && <p class="hint">{error}</p>}
      {timeline && shown !== null && (
        <section class="card timeline" aria-label={`Jahr ${shown}`}>
          <nav class="year-nav" aria-label="Jahre">
            <a href={yearLink(shown - 1)} aria-label={`Jahr ${shown - 1}`}>
              ← {shown - 1}
            </a>
            <h2>
              {shown} <span class="muted">· {entries(total)}</span>
            </h2>
            <a href={yearLink(shown + 1)} aria-label={`Jahr ${shown + 1}`}>
              {shown + 1} →
            </a>
          </nav>
          {total === 0 ? <p class="hint">In diesem Jahr ist nichts eingesteckt.</p> : <Heatmap timeline={timeline} />}
          <Months timeline={timeline} />
          {years.length > 1 && (
            <p class="years">
              Jahre mit Einträgen:{" "}
              {timeline.years.map((entry, index) => (
                <span key={entry.year}>
                  {index > 0 && " · "}
                  {entry.year === shown ? (
                    <strong>{entry.year}</strong>
                  ) : (
                    <a href={yearLink(entry.year)}>{entry.year}</a>
                  )}{" "}
                  <span class="count">({entry.count})</span>
                </span>
              ))}
            </p>
          )}
        </section>
      )}
    </>
  );
}
