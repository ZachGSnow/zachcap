import { describe, expect, it } from "vitest";

import {
  measures,
  one,
  per100,
  perMeeting,
  perMinute,
  shareLimit,
  shown,
  topList,
  trendMeasures,
  WATCH,
  watching,
} from "./coach";
import type { Coach, CoachMeeting, CoachTrend } from "./engine";

const quiet = { count: 0, top: [] as [string, number][], at: [] };

function coach(change: Partial<Coach> = {}): Coach {
  return {
    seconds: 300,
    words: 750,
    share: 0.4,
    speakers: 3,
    words_per_minute: 150,
    questions: 4,
    sounds: null,
    filler_words: quiet,
    hedges: quiet,
    interruptions: { count: 0, at: [] },
    long_stretches: [],
    longest: { at: 12, seconds: 41 },
    ...change,
  };
}

const byKey = (found: ReturnType<typeof measures>) => Object.fromEntries(found.map((m) => [m.key, m]));

describe("rates", () => {
  it("need enough talk to mean anything", () => {
    expect(perMinute(3, 60)).toBe(3);
    expect(perMinute(3, 19)).toBeNull();
    expect(per100(2, 100)).toBe(2);
    expect(per100(2, 49)).toBeNull();
    expect(one(3.14159)).toBe("3.1");
    expect(one(12.6)).toBe("13");
  });

  it("let you have more of the talk with fewer people", () => {
    expect(shareLimit(1)).toBeNull();
    expect(shareLimit(2)).toBe(0.75);
    expect(shareLimit(3)).toBe(WATCH.share);
    expect(shareLimit(6)).toBe(WATCH.share);
  });

  it("show the most said first, a few of them", () => {
    expect(topList([["um", 8], ["uh", 4], ["er", 1], ["ah", 1], ["hmm", 1]])).toBe("um 8, uh 4, er 1, ah 1");
  });
});

describe("one meeting", () => {
  it("says um and uh weren't counted rather than none", () => {
    const sounds = byKey(measures(coach())).sounds;
    expect(sounds.value).toBe("Not counted");
    expect(sounds.watch).toBe(false);
    expect(sounds.detail).toContain("Count um and uh");
  });

  it("flags what is worth watching, with why and what to try", () => {
    const found = byKey(
      measures(
        coach({
          sounds: { count: 25, top: [["um", 15], ["uh", 10]], at: [1, 2] },
          filler_words: { count: 20, top: [["you know", 12], ["like", 8]], at: [3] },
          hedges: { count: 10, top: [["I think", 10]], at: [4] },
          interruptions: { count: 3, at: [5, 6, 7] },
          words_per_minute: 182,
          long_stretches: [{ at: 40, seconds: 95 }],
          longest: { at: 40, seconds: 95 },
          share: 0.8,
          speakers: 2,
        }),
      ),
    );
    expect(found.sounds).toMatchObject({ value: "25 (5.0 a minute)", detail: "um 15, uh 10", watch: true, at: [1, 2] });
    expect(found.sounds.why).toBe("More than 4 a minute");
    expect(found.sounds).toMatchObject({ headline: "5.0", unit: "a minute" });
    expect(found.interruptions).toMatchObject({ headline: "3", unit: "times" });
    expect(found.filler_words).toMatchObject({ value: "20 (2.7 per 100 words)", watch: true });
    expect(found.hedges).toMatchObject({ value: "10 (1.3 per 100 words)", watch: false, tip: "" });
    expect(found.interruptions).toMatchObject({ value: "3 times", watch: true, at: [5, 6, 7] });
    expect(found.pace).toMatchObject({ watch: true, why: "Faster than 170 words a minute" });
    expect(found.stretches).toMatchObject({ value: "1 over 1:30", watch: true, at: [40] });
    expect(found.stretches.detail).toBe("The longest 01:35, at 00:40");
    expect(found.share).toMatchObject({ value: "80%", watch: true, why: "More than 75% with 2 people talking" });
    expect(Object.values(found).every((m) => m.watch === (m.tip !== ""))).toBe(true);
  });

  it("doesn't flag a habit from a handful", () => {
    const found = byKey(measures(coach({ seconds: 30, words: 60, sounds: { count: 2, top: [["um", 2]], at: [1] } })));
    expect(found.sounds.watch).toBe(false); // 4 a minute, but only two
    expect(found.sounds.value).toBe("2 (4.0 a minute)");
  });

  it("leaves out your share when nobody else talked, and a slow pace is worth watching too", () => {
    const found = byKey(measures(coach({ speakers: 1, share: 1, words_per_minute: 95 })));
    expect(found.share).toBeUndefined();
    expect(found.pace).toMatchObject({ watch: true, why: "Slower than 110 words a minute" });
    expect(byKey(measures(coach({ words_per_minute: null }))).pace).toMatchObject({ value: "-", watch: false });
  });
});

function meeting(change: Partial<CoachMeeting> = {}): CoachMeeting {
  return {
    id: 1,
    title: "Sync",
    started_at: "2026-12-01T09:00:00",
    seconds: 600,
    words: 1500,
    share: 0.5,
    speakers: 2,
    words_per_minute: 150,
    questions: 2,
    sounds: null,
    sounds_top: [],
    filler_words: 15,
    filler_words_top: [["you know", 15]],
    hedges: 6,
    hedges_top: [["I think", 6]],
    interruptions: 1,
    long_stretches: 0,
    longest: 50,
    ...change,
  };
}

function trend(meetings: CoachMeeting[], counting = false): CoachTrend {
  const listened = meetings.filter((m) => m.sounds !== null);
  return {
    days: 90,
    first: "2026-09-05",
    counting,
    meetings,
    totals: {
      meetings: meetings.length,
      seconds: meetings.reduce((sum, m) => sum + m.seconds, 0),
      words: meetings.reduce((sum, m) => sum + m.words, 0),
      words_per_minute: 150,
      share: 0.5,
      questions: 4,
      sounds: listened.length ? listened.reduce((sum, m) => sum + (m.sounds ?? 0), 0) : null,
      sounds_seconds: listened.reduce((sum, m) => sum + m.seconds, 0),
      sounds_meetings: listened.length,
      sounds_top: listened.length ? [["um", 30]] : [],
      filler_words: meetings.reduce((sum, m) => sum + m.filler_words, 0),
      filler_words_top: [["you know", 30]],
      hedges: meetings.reduce((sum, m) => sum + m.hedges, 0),
      hedges_top: [["I think", 12]],
      interruptions: meetings.reduce((sum, m) => sum + m.interruptions, 0),
      long_stretches: meetings.reduce((sum, m) => sum + m.long_stretches, 0),
    },
  };
}

describe("over many meetings", () => {
  it("says where um and uh were counted, and how to count them", () => {
    expect(byKey(trendMeasures(trend([meeting()]))).sounds.detail).toContain("Turn on Count um and uh");
    expect(byKey(trendMeasures(trend([meeting()], true))).sounds.detail).toContain("Process an older meeting again");
    const some = byKey(trendMeasures(trend([meeting({ id: 1, sounds: 30 }), meeting({ id: 2 })], true))).sounds;
    expect(some.value).toBe("30 (3.0 a minute)"); // over the ten minutes counted, not twenty
    expect(some.detail).toBe("Counted in 1 of 2 meetings. um 30");
  });

  it("averages interrupting per meeting, and flags long stretches in half of them", () => {
    const found = byKey(trendMeasures(trend([meeting({ interruptions: 3, long_stretches: 1 }), meeting({ interruptions: 1, long_stretches: 1 })])));
    expect(found.interruptions).toMatchObject({ value: "2.0 a meeting", detail: "4 times in 2 meetings", watch: true });
    expect(found.stretches).toMatchObject({ value: "2 over 1:30", watch: true });
    expect(found.filler_words).toMatchObject({ value: "30 (1.0 per 100 words)", watch: false });
  });

  it("gives each meeting's value for its little chart", () => {
    const meetings = [meeting({ sounds: 20, seconds: 600 }), meeting({ speakers: 1, share: 1, words: 40 })];
    expect(perMeeting(meetings, "sounds")).toEqual([2, null]);
    expect(perMeeting(meetings, "share")).toEqual([0.5, null]);
    expect(perMeeting(meetings, "filler_words")).toEqual([1, null]);
    expect(perMeeting(meetings, "stretches")).toEqual([50, 50]);
    expect(shown("sounds", null)).toBe("Not counted");
    expect(shown("sounds", 2)).toBe("2.0 a minute");
    expect(shown("stretches", 95)).toBe("longest 01:35");
    expect(shown("stretches", 16.6)).toBe("longest 00:17"); // as the Conversation card rounds it
    expect(shown("share", 0.456)).toBe("46% of the talk");
    expect(shown("interruptions", 1)).toBe("1 time");
  });

  it("tells what was worth watching in each meeting, by the same rules", () => {
    expect([...watching(meeting())]).toEqual([]);
    const busy = meeting({ sounds: 50, interruptions: 3, words_per_minute: 190, long_stretches: 1, share: 0.8 });
    expect([...watching(busy)].sort()).toEqual(["interruptions", "pace", "share", "sounds", "stretches"]);
    expect([...watching(meeting({ sounds: 2, seconds: 20 }))]).toEqual([]); // two is no habit
  });
});
