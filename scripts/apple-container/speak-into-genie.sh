#!/usr/bin/env bash
# Play an audio file into the genie's microphone, so a spoken test case can be
# replayed exactly instead of performed into a laptop mic each time.
#
# The routing, and why it is shaped this way:
#
#   file --> "Genie Monitor" (multi-output) --+--> MacBook Pro Speakers  (you hear it)
#                                             +--> BlackHole 2ch         (genie hears it)
#
#   genie's spoken reply --> the system default output, which contains no BlackHole
#
# The second line is the whole point. Making a BlackHole-containing device the
# *system default output* would send the genie's own reply back into its own
# microphone, and it would answer itself forever. Chrome's echo cancellation does
# not save you: it is tuned for a room with a speaker and a mic, not a bit-exact
# virtual loopback. Targeting the file at a device by name - rather than routing
# everything through one - makes that loop impossible to express rather than
# merely avoided.
#
# Usage:  speak-into-genie.sh <audio-file> [output-device]
#         speak-into-genie.sh --restore
set -euo pipefail

MONITOR_DEVICE="${2:-Genie Monitor}"   # fans out to speakers + BlackHole
CAPTURE_DEVICE="BlackHole 2ch"         # what the browser records from
STATE="${TMPDIR:-/tmp}/genie-audio-prev.env"

die() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
note() { printf '\033[33m%s\033[0m\n' "$*"; }
ok()   { printf '\033[32m%s\033[0m\n' "$*"; }

command -v SwitchAudioSource >/dev/null || die "SwitchAudioSource missing - brew install switchaudio-osx"
command -v sox >/dev/null               || die "sox missing - brew install sox"

device_exists() { SwitchAudioSource -a -t "$2" | grep -Fxq "$1"; }

# --- restore -----------------------------------------------------------------
if [[ "${1:-}" == "--restore" ]]; then
    [[ -f "$STATE" ]] || die "no saved devices at $STATE - nothing to restore"
    # shellcheck disable=SC1090
    source "$STATE"
    device_exists "$PREV_INPUT" input \
        || die "saved input device \"$PREV_INPUT\" is no longer present - select one yourself"
    device_exists "$PREV_OUTPUT" output \
        || die "saved output device \"$PREV_OUTPUT\" is no longer present - select one yourself"
    SwitchAudioSource -t input  -s "$PREV_INPUT"  >/dev/null || die "could not restore input"
    SwitchAudioSource -t output -s "$PREV_OUTPUT" >/dev/null || die "could not restore output"
    ok "restored  input=$PREV_INPUT  output=$PREV_OUTPUT"
    exit 0
fi

FILE="${1:-}"
[[ -n "$FILE" ]] || die "usage: $(basename "$0") <audio-file> [output-device]  |  --restore"
[[ -f "$FILE" ]] || die "no such file: $FILE"

# Resolve device names against reality before anything opens a stream. A name that
# does not exist is a typo or a device that got unplugged, and sox would otherwise
# open some other device and play into it silently.
device_exists "$MONITOR_DEVICE" output \
    || die "no output device \"$MONITOR_DEVICE\". Present: $(SwitchAudioSource -a -t output | paste -sd'\n' - | tr '\n' '@' | sed 's/@/, /g; s/, $//')"
device_exists "$CAPTURE_DEVICE" input \
    || die "no input device \"$CAPTURE_DEVICE\" - is BlackHole installed?"

# --- point the system input at BlackHole, remembering what it was -------------
CURRENT_INPUT="$(SwitchAudioSource -c -t input)"
if [[ "$CURRENT_INPUT" != "$CAPTURE_DEVICE" ]]; then
    { printf 'PREV_INPUT=%q\n'  "$CURRENT_INPUT"
      printf 'PREV_OUTPUT=%q\n' "$(SwitchAudioSource -c -t output)"; } > "$STATE"
    SwitchAudioSource -t input -s "$CAPTURE_DEVICE" >/dev/null \
        || die "could not select $CAPTURE_DEVICE as input"
    note "input -> $CAPTURE_DEVICE   (was $CURRENT_INPUT; $(basename "$0") --restore puts it back)"
fi

# Refuse to play into a default output that would feed the capture device: that is
# the self-conversation loop, and it is worth catching before six seconds of audio
# rather than after a confusing transcript.
CURRENT_OUTPUT="$(SwitchAudioSource -c -t output)"
[[ "$CURRENT_OUTPUT" != "$CAPTURE_DEVICE" && "$CURRENT_OUTPUT" != "$MONITOR_DEVICE" ]] \
    || die "system output is \"$CURRENT_OUTPUT\", which feeds $CAPTURE_DEVICE - the genie would hear its own reply.
       Fix: SwitchAudioSource -t output -s \"MacBook Pro Speakers\""

DURATION="$(soxi -D "$FILE")" || die "sox cannot read $FILE"
note "playing $(basename "$FILE") (${DURATION}s) -> $MONITOR_DEVICE"

# 48 kHz stereo is what BlackHole presents; sox resamples whatever came in.
AUDIODEV="$MONITOR_DEVICE" play -q "$FILE" rate 48000 channels 2 \
    || die "playback to \"$MONITOR_DEVICE\" failed"

ok "done - genie captured $(basename "$FILE") via $CAPTURE_DEVICE"
