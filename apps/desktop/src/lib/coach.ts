import type { Coach, CoachCount, CoachMeeting, CoachTrend } from "@/lib/engine";
import { clock } from "@/lib/format";

/** Where a number is worth watching: speaking coaches' rules of thumb, kept loose. A rate is
 * only flagged with at least WATCH.least of the thing (one um in ten seconds is no habit). */
export const WATCH = {
  soundsPerMinute: 4,
  fillerWordsPer100: 2,
  hedgesPer100: 3,
  /** In one meeting. */
  interruptions: 3,
  /** On average, over a stretch of meetings. */
  interruptionsPerMeeting: 2,
  fast: 170,
  slow: 110,
  /** Of the talk, with two or more others; with one other person, three quarters. */
  share: 0.6,
  least: 3,
};

export type MeasureKey =
  | "sounds"
  | "filler_words"
  | "hedges"
  | "interruptions"
  | "pace"
  | "stretches"
  | "share"
  | "questions";

export type Measure = {
  key: MeasureKey;
  label: string;
  /** The number as shown ("12 (3.1 a minute)"). */
  value: string;
  /** The number on its own, and what it counts ("3.1", "a minute"), for a tile. */
  headline: string;
  unit: string;
  /** What it is made of ("um 8, uh 4"), or what it means. */
  detail: string;
  watch: boolean;
  /** Why it is worth watching (empty when it isn't). */
  why: string;
  /** What to try, when it is worth watching. */
  tip: string;
  /** When they happened, to play them (seconds into the meeting). */
  at: number[];
};

export const TIPS: Record<MeasureKey, string> = {
  sounds: "Pause instead: a second of silence sounds surer than um, and gives you the same time to think.",
  filler_words: "Notice your favorite one. A short pause can take its place.",
  hedges: 'Say what you think without the cushion: "Thursday works" lands better than "I think maybe Thursday could work".',
  interruptions: "Let the other side finish: wait a beat after they stop before you start.",
  pace: "",
  stretches: "Check in after a minute or so: ask a question, or hand it over.",
  share: "Ask more and leave room: the others got less than their share of the talk.",
  questions: "",
};
const FAST_TIP = "Slow down at the points that matter, and pause between them.";
const PER_100 = "per 100 words";
const SLOW_TIP = "Keep it moving: shorter sentences help.";

/** A rate shown with one decimal under ten ("3.1"), whole above. */
export function one(value: number): string {
  return value < 10 ? value.toFixed(1) : String(Math.round(value));
}

/** How many a minute of your talk (null under 20 seconds of it). */
export function perMinute(count: number, seconds: number): number | null {
  return seconds >= 20 ? (count / seconds) * 60 : null;
}

/** How many per 100 of your words (null under 50 of them). */
export function per100(count: number, words: number): number | null {
  return words >= 50 ? (count / words) * 100 : null;
}

/** Your part of the talk that is worth watching, with this many people talking (you too);
 * null when you were the only one. */
export function shareLimit(speakers: number): number | null {
  return speakers > 1 ? Math.max(WATCH.share, 1.5 / speakers) : null;
}

/** The most said, as a short list ("um 8, uh 4"). */
export function topList(top: [string, number][], most = 4): string {
  return top
    .slice(0, most)
    .map(([what, n]) => `${what} ${n}`)
    .join(", ");
}

function times(n: number, what = "time"): string {
  return `${n} ${what}${n === 1 ? "" : "s"}`;
}

function counted(
  key: "sounds" | "filler_words" | "hedges",
  label: string,
  found: CoachCount,
  rate: number | null,
  unit: string,
  limit: number,
): Measure {
  const watch = rate !== null && rate > limit && found.count >= WATCH.least;
  return {
    key,
    label,
    value: found.count === 0 ? "None" : rate === null ? String(found.count) : `${found.count} (${one(rate)} ${unit})`,
    headline: rate === null ? String(found.count) : one(rate),
    unit: rate === null ? (found.count === 1 ? "time" : "times") : unit,
    detail: topList(found.top),
    watch,
    why: watch ? `More than ${limit} ${unit}` : "",
    tip: watch ? TIPS[key] : "",
    at: found.at,
  };
}

function notCounted(meetings?: string): Measure {
  return {
    key: "sounds",
    label: "Um and uh",
    value: "Not counted",
    headline: "-",
    unit: "not counted",
    detail:
      meetings ??
      "Whisper leaves them out of transcripts. Turn on Count um and uh in Settings, Transcription, then process the meeting again.",
    watch: false,
    why: "",
    tip: "",
    at: [],
  };
}

function pace(wordsPerMinute: number | null): Measure {
  const fast = wordsPerMinute !== null && wordsPerMinute > WATCH.fast;
  const slow = wordsPerMinute !== null && wordsPerMinute < WATCH.slow;
  return {
    key: "pace",
    label: "Pace",
    value: wordsPerMinute === null ? "-" : `${wordsPerMinute} words a minute`,
    headline: wordsPerMinute === null ? "-" : String(wordsPerMinute),
    unit: "words a minute",
    detail: wordsPerMinute === null ? "Too little talk to tell" : "Counting only the time you were talking",
    watch: fast || slow,
    why: fast ? `Faster than ${WATCH.fast} words a minute` : slow ? `Slower than ${WATCH.slow} words a minute` : "",
    tip: fast ? FAST_TIP : slow ? SLOW_TIP : "",
    at: [],
  };
}

/** How you spoke in one meeting, measure by measure. */
export function measures(coach: Coach): Measure[] {
  const found: Measure[] = [];
  const { sounds, filler_words: fillers, hedges } = coach;
  found.push(
    sounds
      ? counted("sounds", "Um and uh", sounds, perMinute(sounds.count, coach.seconds), "a minute", WATCH.soundsPerMinute)
      : notCounted(),
    counted("filler_words", "Filler words", fillers, per100(fillers.count, coach.words), PER_100, WATCH.fillerWordsPer100),
    counted("hedges", "Hedging", hedges, per100(hedges.count, coach.words), PER_100, WATCH.hedgesPer100),
  );
  const cutIn = coach.interruptions.count;
  const interrupting = cutIn >= WATCH.interruptions;
  found.push({
    key: "interruptions",
    label: "Interrupting",
    value: cutIn === 0 ? "None" : times(cutIn),
    headline: String(cutIn),
    unit: cutIn === 1 ? "time" : "times",
    detail: "Started while someone on the other side of the call was still talking",
    watch: interrupting,
    why: interrupting ? `${WATCH.interruptions} times or more` : "",
    tip: interrupting ? TIPS.interruptions : "",
    at: coach.interruptions.at,
  });
  found.push(pace(coach.words_per_minute));
  const long = coach.long_stretches;
  found.push({
    key: "stretches",
    label: "Long stretches",
    value: long.length ? `${long.length} over 1:30` : "None",
    headline: String(long.length),
    unit: "over 1:30",
    detail: coach.longest ? `The longest ${clock(Math.round(coach.longest.seconds))}, at ${clock(coach.longest.at)}` : "",
    watch: long.length > 0,
    why: long.length ? "A minute and a half or more without a break" : "",
    tip: long.length ? TIPS.stretches : "",
    at: long.map((stretch) => stretch.at),
  });
  const limit = shareLimit(coach.speakers);
  if (coach.share !== null && limit !== null) {
    const watch = coach.share > limit;
    found.push({
      key: "share",
      label: "Your share of the talk",
      value: `${Math.round(coach.share * 100)}%`,
      headline: `${Math.round(coach.share * 100)}%`,
      unit: "of the talk",
      detail: `${coach.speakers} people talking`,
      watch,
      why: watch ? `More than ${Math.round(limit * 100)}% with ${coach.speakers} people talking` : "",
      tip: watch ? TIPS.share : "",
      at: [],
    });
  }
  found.push({
    key: "questions",
    label: "Questions",
    value: String(coach.questions),
    headline: String(coach.questions),
    unit: coach.questions === 1 ? "question" : "questions",
    detail: "Lines of yours that end with a question mark",
    watch: false,
    why: "",
    tip: "",
    at: [],
  });
  return found;
}

/** How you spoke over a stretch of meetings, measure by measure. */
export function trendMeasures(trend: CoachTrend): Measure[] {
  const t = trend.totals;
  const found: Measure[] = [];
  if (t.sounds === null) {
    found.push(
      notCounted(
        trend.counting
          ? "Counted in meetings processed since it was turned on. Process an older meeting again to count it."
          : "Whisper leaves them out of transcripts. Turn on Count um and uh in Settings, Transcription.",
      ),
    );
  } else {
    const all = { count: t.sounds, top: t.sounds_top, at: [] };
    const sounds = counted("sounds", "Um and uh", all, perMinute(t.sounds, t.sounds_seconds), "a minute", WATCH.soundsPerMinute);
    const some = t.sounds_meetings < t.meetings ? `Counted in ${t.sounds_meetings} of ${t.meetings} meetings. ` : "";
    found.push({ ...sounds, detail: `${some}${sounds.detail}`.trim() });
  }
  const fillers = { count: t.filler_words, top: t.filler_words_top, at: [] };
  const hedges = { count: t.hedges, top: t.hedges_top, at: [] };
  found.push(
    counted("filler_words", "Filler words", fillers, per100(t.filler_words, t.words), PER_100, WATCH.fillerWordsPer100),
    counted("hedges", "Hedging", hedges, per100(t.hedges, t.words), PER_100, WATCH.hedgesPer100),
  );
  const perMeeting = t.meetings ? t.interruptions / t.meetings : 0;
  const interrupting = perMeeting >= WATCH.interruptionsPerMeeting;
  found.push({
    key: "interruptions",
    label: "Interrupting",
    value: t.interruptions === 0 ? "None" : `${one(perMeeting)} a meeting`,
    headline: one(perMeeting),
    unit: "a meeting",
    detail: `${times(t.interruptions)} in ${times(t.meetings, "meeting")}`,
    watch: interrupting,
    why: interrupting ? `${WATCH.interruptionsPerMeeting} a meeting or more` : "",
    tip: interrupting ? TIPS.interruptions : "",
    at: [],
  });
  found.push(pace(t.words_per_minute));
  const often = t.long_stretches > 0 && t.long_stretches >= Math.max(2, t.meetings / 2);
  found.push({
    key: "stretches",
    label: "Long stretches",
    value: t.long_stretches ? `${t.long_stretches} over 1:30` : "None",
    headline: String(t.long_stretches),
    unit: "over 1:30",
    detail: `In ${times(t.meetings, "meeting")}`,
    watch: often,
    why: often ? "In half your meetings or more" : "",
    tip: often ? TIPS.stretches : "",
    at: [],
  });
  if (t.share !== null) {
    const watch = t.share > WATCH.share;
    found.push({
      key: "share",
      label: "Your share of the talk",
      value: `${Math.round(t.share * 100)}%`,
      headline: `${Math.round(t.share * 100)}%`,
      unit: "of the talk",
      detail: "On average, in meetings with somebody else",
      watch,
      why: watch ? `More than ${Math.round(WATCH.share * 100)}% on average` : "",
      tip: watch ? TIPS.share : "",
      at: [],
    });
  }
  return found;
}

/** A measure for each meeting, oldest first, for its little chart (null: can't be told). */
export function perMeeting(meetings: CoachMeeting[], key: MeasureKey): (number | null)[] {
  return meetings.map((m) => {
    switch (key) {
      case "sounds":
        return m.sounds === null ? null : perMinute(m.sounds, m.seconds);
      case "filler_words":
        return per100(m.filler_words, m.words);
      case "hedges":
        return per100(m.hedges, m.words);
      case "interruptions":
        return m.interruptions;
      case "pace":
        return m.words_per_minute;
      case "stretches":
        return m.longest;
      case "share":
        return m.speakers > 1 ? m.share : null;
      case "questions":
        return m.questions;
    }
  });
}

/** One meeting's value of a measure, as its little chart shows it. */
export function shown(key: MeasureKey, value: number | null): string {
  if (value === null) return key === "sounds" ? "Not counted" : "-";
  switch (key) {
    case "sounds":
      return `${one(value)} a minute`;
    case "filler_words":
    case "hedges":
      return `${one(value)} per 100 words`;
    case "interruptions":
      return times(value);
    case "pace":
      return `${value} words a minute`;
    case "stretches":
      return `longest ${clock(Math.round(value))}`;
    case "share":
      return `${Math.round(value * 100)}% of the talk`;
    case "questions":
      return times(value, "question");
  }
}

/** What is worth watching in one meeting of a stretch, by the same rules as its own page. */
export function watching(m: CoachMeeting): Set<MeasureKey> {
  const found = new Set<MeasureKey>();
  const over = (count: number, rate: number | null, limit: number) =>
    rate !== null && rate > limit && count >= WATCH.least;
  if (m.sounds !== null && over(m.sounds, perMinute(m.sounds, m.seconds), WATCH.soundsPerMinute)) found.add("sounds");
  if (over(m.filler_words, per100(m.filler_words, m.words), WATCH.fillerWordsPer100)) found.add("filler_words");
  if (over(m.hedges, per100(m.hedges, m.words), WATCH.hedgesPer100)) found.add("hedges");
  if (m.interruptions >= WATCH.interruptions) found.add("interruptions");
  const wpm = m.words_per_minute;
  if (wpm !== null && (wpm > WATCH.fast || wpm < WATCH.slow)) found.add("pace");
  if (m.long_stretches > 0) found.add("stretches");
  const limit = shareLimit(m.speakers);
  if (m.share !== null && limit !== null && m.share > limit) found.add("share");
  return found;
}
