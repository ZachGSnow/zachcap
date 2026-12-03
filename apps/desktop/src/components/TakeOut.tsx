import { Loader2, Undo2, UserMinus, VolumeX } from "lucide-react";
import { useId, useState } from "react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import type { Person, RemovedVoice, Speaker } from "@/lib/engine";
import { minutes } from "@/lib/format";
import { knownAs, takeOutStart, voiceName } from "@/lib/voices";

export type TakeOutChoice = { later: boolean; name: string; silence: boolean };

function Choice({
  label,
  help,
  checked,
  disabled,
  onChange,
}: {
  label: string;
  help: string;
  checked: boolean;
  disabled?: boolean;
  onChange: (on: boolean) => void;
}) {
  const id = useId();
  return (
    <div className="flex items-start gap-3">
      <Switch
        id={id}
        className="mt-0.5"
        checked={checked}
        disabled={disabled}
        aria-describedby={`${id}-help`}
        onCheckedChange={onChange}
      />
      <div className="grid gap-1">
        <label htmlFor={id} className="text-sm font-medium">
          {label}
        </label>
        <p id={`${id}-help`} className="text-xs text-muted-foreground">
          {help}
        </p>
      </div>
    </div>
  );
}

/** Take a voice out of a meeting: somebody who isn't in it, talking near you. Its lines leave
 * the transcript and everything made from it, and can be brought back. Their voice can be
 * learned so they are taken out of later meetings too, and silenced in the recording (for
 * good). Give it a ``key`` per voice: each opens with its own choices. */
export function TakeOutDialog({
  voice,
  people,
  lines,
  audioRemoved,
  onCancel,
  onConfirm,
}: {
  voice: Speaker | null;
  people: Person[];
  /** How many lines of the transcript are theirs. */
  lines: number;
  /** The recording was deleted: there's nothing to silence. */
  audioRemoved: boolean;
  onCancel: () => void;
  /** Resolves when it's done (or failed: the dialog stays open then). */
  onConfirm: (choice: TakeOutChoice) => Promise<boolean>;
}) {
  const known = voice ? knownAs(voice, people) : undefined;
  const [start] = useState(() => (voice ? takeOutStart(voice, people) : { later: false, name: "" }));
  const [later, setLater] = useState(start.later);
  const [name, setName] = useState(start.name);
  const [silence, setSilence] = useState(false);
  const [busy, setBusy] = useState(false);
  const list = useId();
  if (!voice) return null;
  const shown = voiceName(voice);
  const learnable = voice.voiceprint !== false;

  const run = async () => {
    setBusy(true);
    if (!(await onConfirm({ later: later && learnable, name: known ? "" : name.trim(), silence }))) setBusy(false);
  };

  return (
    <Dialog open onOpenChange={(open) => !open && !busy && onCancel()}>
      <DialogContent className="sm:max-w-lg">
        <DialogHeader>
          <DialogTitle>Take {shown} out of this meeting?</DialogTitle>
          <DialogDescription>
            For somebody who isn't in the meeting, like people talking near you. Their {lines} line
            {lines === 1 ? "" : "s"} leave the transcript, search, Ask and exports, and the summary once it's written
            again. You can bring them back.
          </DialogDescription>
        </DialogHeader>

        <div className="grid gap-4">
          <Choice
            label="Take this voice out of later meetings too"
            help={
              !learnable
                ? "They talked too little for ZachCap to learn their voice."
                : known
                  ? `${known.name} is taken out of every meeting they're recognized in, until you change it on the People page.`
                  : "ZachCap learns this voice and takes it out of every meeting it's recognized in, until you change it on the People page."
            }
            checked={later && learnable}
            disabled={!learnable || busy}
            onChange={setLater}
          />
          {later && learnable && !known && (
            <div className="ml-12 grid gap-1.5">
              <label htmlFor={`${list}-name`} className="text-xs font-medium text-muted-foreground">
                Who is it? (optional)
              </label>
              <Input
                id={`${list}-name`}
                list={list}
                placeholder="Background voice"
                value={name}
                disabled={busy}
                onChange={(event) => setName(event.target.value)}
                className="h-8"
              />
              <datalist id={list}>
                {people
                  .filter((person) => !person.is_me)
                  .map((person) => (
                    <option key={person.id} value={person.name} />
                  ))}
              </datalist>
            </div>
          )}
          {!audioRemoved && (
            <Choice
              label="Silence them in the recording too"
              help="Only where nobody else in the meeting is talking. This can't be undone: bringing them back brings back their lines, not their audio."
              checked={silence}
              disabled={busy}
              onChange={setSilence}
            />
          )}
        </div>

        <DialogFooter>
          <Button variant="outline" disabled={busy} onClick={onCancel}>
            Cancel
          </Button>
          <Button variant={silence ? "destructive" : "default"} disabled={busy} onClick={() => void run()}>
            {busy ? <Loader2 className="size-4 animate-spin" /> : <UserMinus className="size-4" />}
            Take out
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** The voices taken out of a meeting, under the ones in it: bring one back, or silence it in
 * the recording (asked first: that can't be undone). Nothing is shown when there are none. */
export function RemovedVoices({
  voices,
  audioRemoved,
  onBringBack,
  onSilence,
}: {
  voices: RemovedVoice[];
  audioRemoved: boolean;
  onBringBack: (voice: RemovedVoice) => Promise<unknown>;
  /** Resolves with whether it was silenced. */
  onSilence: (voice: RemovedVoice) => Promise<boolean>;
}) {
  const [silencing, setSilencing] = useState<RemovedVoice | null>(null);
  const [busy, setBusy] = useState<number | null>(null);
  if (voices.length === 0) return null;

  const act = async (voice: RemovedVoice, action: () => Promise<unknown>) => {
    setBusy(voice.id);
    try {
      return await action();
    } finally {
      setBusy(null);
    }
  };

  return (
    <section aria-label="Voices taken out" className="mt-4">
      <h3 className="mb-2 text-xs font-medium tracking-wide text-muted-foreground uppercase">Taken out</h3>
      <div className="divide-y overflow-hidden rounded-xl border">
        {voices.map((voice) => (
          <div key={voice.id} className="flex items-center gap-3 px-3.5 py-2.5 text-sm">
            <div className="min-w-0 flex-1">
              <div className="truncate font-medium text-muted-foreground">{voice.display_name}</div>
              <div className="text-xs text-muted-foreground">
                {voice.track === "mic" ? "Mic" : "Call"} {"\u00b7"} {voice.lines} line{voice.lines === 1 ? "" : "s"}
                {voice.seconds ? ` \u00b7 ${minutes(voice.seconds)}` : ""}
              </div>
            </div>
            {voice.always_removed ? (
              <Badge variant="outline" title="Taken out of every meeting they're recognized in (People page)">
                Every meeting
              </Badge>
            ) : null}
            {voice.silenced_at ? (
              <Badge variant="outline" title="Silenced in the recording">
                Silenced
              </Badge>
            ) : (
              !audioRemoved && (
                <Button
                  size="icon"
                  variant="ghost"
                  className="size-7"
                  title="Silence them in the recording"
                  disabled={busy !== null}
                  onClick={() => setSilencing(voice)}
                >
                  <VolumeX className="size-3.5" />
                </Button>
              )
            )}
            <Button
              size="sm"
              variant="outline"
              disabled={busy !== null}
              onClick={() => void act(voice, () => onBringBack(voice))}
            >
              {busy === voice.id ? <Loader2 className="size-3.5 animate-spin" /> : <Undo2 className="size-3.5" />}
              Bring back
            </Button>
          </div>
        ))}
      </div>
      <p className="mt-2 text-xs text-muted-foreground">
        Their lines stay on this PC, out of the transcript and everything made from it, until you bring them back.
      </p>
      <Dialog open={silencing !== null} onOpenChange={(open) => !open && busy === null && setSilencing(null)}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle>Silence {silencing?.display_name} in the recording?</DialogTitle>
            <DialogDescription>
              Only where nobody else in the meeting is talking. This can't be undone: bringing them back brings back
              their lines, not their audio.
            </DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button variant="outline" disabled={busy !== null} onClick={() => setSilencing(null)}>
              Cancel
            </Button>
            <Button
              variant="destructive"
              disabled={busy !== null}
              onClick={() => {
                const voice = silencing;
                if (voice) void act(voice, () => onSilence(voice)).then((done) => done && setSilencing(null));
              }}
            >
              {busy !== null ? <Loader2 className="size-4 animate-spin" /> : <VolumeX className="size-4" />}
              Silence
            </Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </section>
  );
}
