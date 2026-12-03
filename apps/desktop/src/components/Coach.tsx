import { Eye } from "lucide-react";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { measures, perMeeting, shown, type Measure, type MeasureKey } from "@/lib/coach";
import type { Coach, CoachMeeting } from "@/lib/engine";
import { clock, day, minutes } from "@/lib/format";
import { cn } from "@/lib/utils";

/** "Worth watching": a status, so it has its icon and its words, never the color alone. */
export function WatchMark({ why, short = false }: { why: string; short?: boolean }) {
  return (
    <span
      className="inline-flex items-center gap-1 text-xs font-medium text-amber-700 dark:text-amber-300"
      title={why}
    >
      <Eye className="size-3.5 shrink-0" aria-hidden />
      {short ? <span className="sr-only">Worth watching</span> : "Worth watching"}
    </span>
  );
}

/** When they happened: the first few, to play from each. */
function Moments({ at, onSeek }: { at: number[]; onSeek: (seconds: number) => void }) {
  const first = at.slice(0, 8);
  return (
    <div className="mt-2 flex flex-wrap items-center gap-1">
      {first.map((seconds, index) => (
        <button
          key={`${seconds}-${index}`}
          onClick={() => onSeek(seconds)}
          title={`Play from ${clock(seconds)}`}
          className="rounded-md border px-1.5 py-0.5 font-mono text-[11px] text-muted-foreground tabular-nums outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring/50"
        >
          {clock(seconds)}
        </button>
      ))}
      {at.length > first.length && (
        <span className="text-[11px] text-muted-foreground">and {at.length - first.length} more</span>
      )}
    </div>
  );
}

/** One measure: its number, what it is made of, and, when it is worth watching, why and what
 * to try. */
export function MeasureRow({
  measure,
  onSeek,
  className,
}: {
  measure: Measure;
  onSeek?: (seconds: number) => void;
  className?: string;
}) {
  return (
    <div className={cn("bg-card px-4 py-3", className)}>
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <span className="text-sm font-medium">{measure.label}</span>
        {measure.watch && <WatchMark why={measure.why} />}
        <span className="ml-auto text-sm">{measure.value}</span>
      </div>
      {measure.detail && <p className="mt-0.5 text-xs text-muted-foreground">{measure.detail}</p>}
      {measure.tip && (
        <p className="mt-1.5 text-xs text-pretty">
          <span className="font-medium">{measure.why}.</span> {measure.tip}
        </p>
      )}
      {onSeek && measure.at.length > 0 && <Moments at={measure.at} onSeek={onSeek} />}
    </div>
  );
}

/** How you spoke in this meeting, from your own lines (the voice coach, coach.py). */
export function YourSpeaking({
  coach,
  onSeek,
  onCoach,
}: {
  coach: Coach;
  onSeek: (seconds: number) => void;
  /** Opens the voice coach, for how you do over time. */
  onCoach?: () => void;
}) {
  const found = measures(coach);
  return (
    <section aria-label="Your speaking" className="overflow-hidden rounded-xl border bg-card lg:col-span-2">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 px-4 pt-4 pb-3">
        <h3 className="text-xs font-medium tracking-wide text-muted-foreground uppercase">Your speaking</h3>
        <span className="text-xs text-muted-foreground">
          {minutes(coach.seconds)} of talk, {coach.words} words
        </span>
        {onCoach && (
          <button
            onClick={onCoach}
            className="ml-auto text-xs font-medium underline-offset-4 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-ring/50"
          >
            Over time
          </button>
        )}
      </div>
      <div className="grid gap-px border-t bg-border sm:grid-cols-2">
        {found.map((measure, index) => (
          <MeasureRow
            key={measure.key}
            measure={measure}
            onSeek={onSeek}
            className={cn(found.length % 2 === 1 && index === found.length - 1 && "sm:col-span-2")}
          />
        ))}
      </div>
    </section>
  );
}

/** A measure in each of your last meetings, oldest first: a bar each, the newest in the
 * accent. Hover one for the meeting and its value; the table below has them all. */
export function MeetingBars({ meetings, measure }: { meetings: CoachMeeting[]; measure: MeasureKey }) {
  const values = perMeeting(meetings, measure);
  const top = Math.max(0, ...values.map((value) => value ?? 0));
  return (
    <div className="mt-3 flex h-10 items-end gap-0.5" aria-hidden>
      {values.map((value, index) => {
        const meeting = meetings[index];
        const newest = index === values.length - 1;
        const height = value === null ? 0 : top > 0 ? Math.max(6, (value / top) * 100) : 6;
        return (
          <Tooltip key={meeting.id}>
            <TooltipTrigger asChild>
              <span className="flex h-full max-w-6 min-w-0 flex-1 cursor-default items-end">
                <span
                  className={cn(
                    "w-full rounded-t-[4px] transition-opacity hover:opacity-80",
                    newest ? "bg-primary" : "bg-muted-foreground/40",
                  )}
                  style={{ height: `${height}%` }}
                />
              </span>
            </TooltipTrigger>
            <TooltipContent sideOffset={6} className="max-w-64 flex-col items-start gap-0.5">
              <div className="font-medium">{shown(measure, value)}</div>
              <div className="opacity-80">
                {meeting.title}, {day(meeting.started_at)}
              </div>
            </TooltipContent>
          </Tooltip>
        );
      })}
    </div>
  );
}
