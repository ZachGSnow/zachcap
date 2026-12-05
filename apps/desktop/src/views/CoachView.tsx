import { Speech } from "lucide-react";
import { useState } from "react";

import { MeetingBars, WatchMark } from "@/components/Coach";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { ScrollArea } from "@/components/ui/scroll-area";
import { usePoll } from "@/hooks/usePoll";
import { one, per100, perMinute, trendMeasures, watching, type Measure, type MeasureKey } from "@/lib/coach";
import { api, type CoachMeeting, type CoachTrend } from "@/lib/engine";
import { day, hours, minutes } from "@/lib/format";
import { cn } from "@/lib/utils";

const PERIODS = [
  { days: 30, label: "30 days" },
  { days: 90, label: "90 days" },
  { days: 365, label: "A year" },
];
const BARS = 24; // the last meetings each tile shows a bar for

/** A tile: how you did over the period, and a bar for each of your last meetings. */
function Tile({ measure, meetings }: { measure: Measure; meetings: CoachMeeting[] }) {
  return (
    <div className="flex flex-col rounded-xl border bg-card p-4">
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
        <span className="text-xs font-medium text-muted-foreground">{measure.label}</span>
        {measure.watch && <WatchMark why={measure.why} />}
      </div>
      <div className="mt-1.5 flex items-baseline gap-1.5">
        <span className="text-2xl font-semibold tracking-tight">{measure.headline}</span>
        <span className="text-xs text-muted-foreground">{measure.unit}</span>
      </div>
      <p className="mt-0.5 line-clamp-2 min-h-8 text-xs text-muted-foreground">{measure.detail}</p>
      <div className="mt-auto">
        <MeetingBars meetings={meetings} measure={measure.key} />
      </div>
    </div>
  );
}

/** A table cell's number, with the mark when it is worth watching in that meeting. */
function Cell({ value, watch, why }: { value: string; watch: boolean; why: string }) {
  return (
    <td className="py-2 pl-6 text-right whitespace-nowrap">
      <span className="inline-flex items-center justify-end gap-1">
        {watch && <WatchMark why={why} short />}
        {value}
      </span>
    </td>
  );
}

const WHY: Partial<Record<MeasureKey, string>> = {
  sounds: "Worth watching: more than 4 a minute",
  filler_words: "Worth watching: more than 2 per 100 words",
  hedges: "Worth watching: more than 3 per 100 words",
  interruptions: "Worth watching: 3 times or more",
  pace: "Worth watching: over 170 or under 110 words a minute",
  share: "Worth watching: more than your share of the talk",
};

/** The voice coach: how you speak in meetings, from your own lines, over the last 30, 90 or
 * 365 days. Worked out on this PC from what is already there; nothing is sent anywhere. */
export function CoachView({ onOpen, onSettings }: { onOpen: (meetingId: number) => void; onSettings: () => void }) {
  const [days, setDays] = useState(90);
  const { data, error } = usePoll(() => api<CoachTrend>(`/api/coach?days=${days}`), 0, days);
  const loading = data !== undefined && data.days !== days;
  const found = data ? trendMeasures(data) : [];
  const recent = data ? data.meetings.slice(-BARS) : [];
  const tips = found.filter((measure) => measure.tip);
  const most = data
    ? [...data.totals.sounds_top.slice(0, 4), ...data.totals.filler_words_top.slice(0, 4), ...data.totals.hedges_top.slice(0, 4)]
        .sort((a, b) => b[1] - a[1])
        .slice(0, 10)
    : [];

  return (
    <ScrollArea className="min-h-0 flex-1">
      <div className="mx-auto max-w-5xl px-8 py-8">
        <h1 className="font-heading text-2xl font-semibold tracking-tight">Voice coach</h1>
        <p className="mt-1 max-w-2xl text-sm text-muted-foreground">
          How you speak in meetings, from your own lines: um and uh, filler words, hedging, interrupting, pace and how much
          of the talk is yours. Worked out on this computer; nothing is sent anywhere.
        </p>

        <div className="mt-5 flex flex-wrap items-center gap-1" role="group" aria-label="How far back">
          {PERIODS.map((period) => (
            <Button
              key={period.days}
              size="sm"
              variant={period.days === days ? "secondary" : "ghost"}
              aria-pressed={period.days === days}
              onClick={() => setDays(period.days)}
            >
              {period.label}
            </Button>
          ))}
          {data && data.totals.meetings > 0 && (
            <span className="ml-2 text-xs text-muted-foreground">
              {data.totals.meetings} meeting{data.totals.meetings === 1 ? "" : "s"}, {hours(data.totals.seconds)} of your
              talk
            </span>
          )}
        </div>

        {error && !data && <p className="mt-8 text-sm text-destructive">The voice coach didn't load: {error.message}</p>}

        {data && data.meetings.length === 0 && (
          <div className={cn("mt-14 flex flex-col items-center text-center", loading && "opacity-60")}>
            <div className="flex size-12 items-center justify-center rounded-full bg-muted">
              <Speech className="size-5" />
            </div>
            <p className="mt-4 font-medium">Nothing to coach yet</p>
            <p className="mt-1 max-w-sm text-sm text-muted-foreground">
              The coach reads what you said: the voice that is you. When ZachCap knows your voice in a meeting, or you name
              it You on the meeting's Speakers tab, the meeting shows up here.
            </p>
          </div>
        )}

        {data && data.meetings.length > 0 && (
          <div className={cn("transition-opacity", loading && "opacity-60")}>
            {!data.counting && (
              <div className="mt-6 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border bg-muted/40 px-4 py-3 text-sm">
                <p className="min-w-0 flex-1 text-pretty">
                  Um and uh aren't counted. Whisper leaves them out of transcripts; with{" "}
                  <span className="font-medium">Count um and uh</span> on, it writes them down on your mic while a meeting is
                  processed, so the coach can count them.
                </p>
                <Button size="sm" variant="outline" onClick={onSettings}>
                  Open Settings
                </Button>
              </div>
            )}

            <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {found.map((measure) => (
                <Tile key={measure.key} measure={measure} meetings={recent} />
              ))}
            </div>
            <p className="mt-2 text-xs text-muted-foreground">
              Each bar is one of your last {recent.length === 1 ? "meeting" : `${recent.length} meetings`}, the newest on
              the right.
            </p>

            {tips.length > 0 && (
              <section className="mt-8">
                <h2 className="mb-2 font-medium">What to try</h2>
                <div className="divide-y overflow-hidden rounded-xl border bg-card">
                  {tips.map((measure) => (
                    <div key={measure.key} className="px-4 py-3 text-sm">
                      <span className="font-medium">{measure.label}.</span>{" "}
                      <span className="text-muted-foreground">{measure.why}.</span> {measure.tip}
                    </div>
                  ))}
                </div>
              </section>
            )}

            {most.length > 0 && (
              <section className="mt-8">
                <h2 className="mb-2 font-medium">What you say most</h2>
                <div className="flex flex-wrap gap-1.5">
                  {most.map(([what, n]) => (
                    <Badge key={what} variant="secondary" className="gap-1.5 font-normal">
                      {what}
                      <span className="text-muted-foreground tabular-nums">{n}</span>
                    </Badge>
                  ))}
                </div>
              </section>
            )}

            <section className="mt-8">
              <h2 className="mb-2 font-medium">Meeting by meeting</h2>
              <div className="overflow-x-auto rounded-xl border bg-card">
                <table className="w-full text-sm">
                  <thead>
                    <tr className="text-xs whitespace-nowrap text-muted-foreground">
                      <th className="w-full px-4 py-2 text-left font-normal">Meeting</th>
                      <th className="py-2 pl-6 text-right font-normal">You talked</th>
                      <th className="py-2 pl-6 text-right font-normal">Pace</th>
                      <th className="py-2 pl-6 text-right font-normal" title="Um and uh a minute of your talk">
                        Um and uh
                      </th>
                      <th className="py-2 pl-6 text-right font-normal" title="Per 100 of your words">
                        Filler words
                      </th>
                      <th className="py-2 pl-6 text-right font-normal" title="Per 100 of your words">
                        Hedging
                      </th>
                      <th className="py-2 pl-6 text-right font-normal">Interrupting</th>
                      <th className="py-2 pr-4 pl-6 text-right font-normal">Share</th>
                    </tr>
                  </thead>
                  <tbody className="tabular-nums">
                    {[...data.meetings].reverse().map((m) => {
                      const watch = watching(m);
                      const sounds = m.sounds === null ? null : perMinute(m.sounds, m.seconds);
                      const fillers = per100(m.filler_words, m.words);
                      const hedges = per100(m.hedges, m.words);
                      return (
                        <tr
                          key={m.id}
                          onClick={() => onOpen(m.id)}
                          className="cursor-pointer border-t transition-colors hover:bg-muted/50"
                        >
                          <td className="max-w-0 px-4 py-2">
                            <button
                              onClick={(event) => {
                                event.stopPropagation();
                                onOpen(m.id);
                              }}
                              className="flex w-full min-w-0 items-baseline gap-2 text-left outline-none focus-visible:ring-2 focus-visible:ring-ring/50"
                            >
                              <span className="w-14 shrink-0 text-xs text-muted-foreground">{day(m.started_at)}</span>
                              <span className="truncate font-medium">{m.title}</span>
                            </button>
                          </td>
                          <Cell value={minutes(m.seconds)} watch={false} why="" />
                          <Cell value={m.words_per_minute ? String(m.words_per_minute) : "-"} watch={watch.has("pace")} why={WHY.pace ?? ""} />
                          <Cell value={sounds === null ? "-" : one(sounds)} watch={watch.has("sounds")} why={WHY.sounds ?? ""} />
                          <Cell value={fillers === null ? "-" : one(fillers)} watch={watch.has("filler_words")} why={WHY.filler_words ?? ""} />
                          <Cell value={hedges === null ? "-" : one(hedges)} watch={watch.has("hedges")} why={WHY.hedges ?? ""} />
                          <Cell value={String(m.interruptions)} watch={watch.has("interruptions")} why={WHY.interruptions ?? ""} />
                          <td className="py-2 pr-4 pl-6 text-right whitespace-nowrap">
                            <span className="inline-flex items-center justify-end gap-1">
                              {watch.has("share") && <WatchMark why={WHY.share ?? ""} short />}
                              {m.share !== null && m.speakers > 1 ? `${Math.round(m.share * 100)}%` : "-"}
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <p className="mt-2 text-xs text-muted-foreground">
                Um and uh are a minute of your talk; filler words and hedging per 100 of your words. A dash: too little
                talk to tell, or um and uh weren't counted.
              </p>
            </section>
          </div>
        )}
      </div>
    </ScrollArea>
  );
}
