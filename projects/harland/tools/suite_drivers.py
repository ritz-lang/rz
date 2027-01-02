#!/usr/bin/env python3
"""The host's hands in a boot suite: what types at a test, listens to it, and
looks at its screen while the guest runs.

boot_suite.py makes a Drivers for each boot of a suite that has any here. It
polls the serial log, and at `TEST <name> START` starts that test's `play`
on a thread of its own; `play` drives the guest through QMP, or watches the
QEMU that runs it, and returns the problems it saw and what it measured
(Measured). When the boot is over, `judge` reads the test's log and what was
recorded of it. A problem from either fails the test; a measurement joins
the test's log, where its check in suite_checks.py reads it.

What a machine that records sound has to provide in the work directory
(suite_machine.sh):

  keys.qmp    a QMP socket, for `play`
  sound.wav   what the HD Audio codec was given, 48 kHz s16 stereo
  trace.log   QEMU's -D file, with the trace event hda_audio_overrun on

On such a machine the sound is cut where each test ends (Recorder). A test
that plays the moment it starts goes after one that plays nothing, so the
cut before it is made in time.

  suite_drivers.py prismd-image WORK   write suite prismd's fixtures into
                                       WORK and print the mkinitramfs.py
                                       arguments that put them in the image,
                                       one a line
"""

from __future__ import annotations

import contextlib
import io
import re
import struct
import sys
import threading
import time
import wave
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECTS = HERE.parents[1]
# The apps' own checks, beside the apps. Named by path: ritz0_scope.py reads
# the paths a boot's scripts name to know which changes reach the boot.
for _module in (
        "projects/vidz/tools/vidz_clip.py",
        "projects/imgview/tools/imgview_screen.py",
        "projects/richtext/tools/richtext_keys.py",
        "projects/jamz/tools/jamz_window.py"):
    sys.path.insert(0, str((PROJECTS.parent / _module).parent))
sys.path.insert(0, str(HERE))

import fbcon_screen  # noqa: E402
import imgview_screen  # noqa: E402
import jamz_reference  # noqa: E402
import jamz_window  # noqa: E402
import richtext_keys  # noqa: E402
import vcpu_steal  # noqa: E402
import vidz_clip  # noqa: E402
import wav_continuity  # noqa: E402

QMP_CONNECT_S = 30.0
POLL_S = 0.05
SOUND = "sound.wav"
TRACE = "trace.log"
WAV_HEADER_BYTES = 44
# How long a test's `play` may run on after its test ended.
JOIN_S = 10.0

# Terminal control strings (ESC ] ... BEL) a line may start with: lx marks
# who holds the terminal with them, on no line of their own.
_OSC = r"(?:\x1b\][^\x07\n]*\x07)*"
_START = re.compile(rf"^{_OSC}(?:SUITE (\S+) BOOT .*|TEST (\S+) (START|PASS|FAIL|TIMEOUT)(?: .*)?)\r?$", re.M)


@dataclass(frozen=True)
class Measured:
    """A line a `play` measured: it ends its test's log, and fails nothing."""
    line: str


class Stage:
    """One test, to its `play`: its log so far, QMP, and the QEMU that runs
    it (`qemu`, its pid; None when the boot did not say)."""

    def __init__(self, work: Path, serial: Path, start: int, qemu: int | None = None) -> None:
        self.work = work
        self.qemu = qemu
        self.over = threading.Event()   # the test has ended
        self._serial = serial
        self._start = start

    def text(self) -> str:
        """The serial log from the test's start."""
        with open(self._serial, "rb") as f:
            f.seek(self._start)
            return f.read().decode(errors="replace")

    def wait_for(self, line: str) -> bool:
        """Wait until the log holds `line`; False when the test ends first."""
        while line not in self.text():
            if self.over.wait(POLL_S):
                return line in self.text()
        return True

    def next_match(self, pattern: re.Pattern[str], at: int) -> re.Match[str] | None:
        """The first match of `pattern` in the log at or after `at`, once
        the log has one; None when the test ends first."""
        while (m := pattern.search(self.text(), at)) is None:
            if self.over.wait(POLL_S):
                return pattern.search(self.text(), at)
        return m

    def sleep(self, secs: float) -> None:
        self.over.wait(secs)

    def qmp(self) -> fbcon_screen.Qmp:
        return fbcon_screen.Qmp(str(self.work / "keys.qmp"), time.monotonic() + QMP_CONNECT_S)


@dataclass
class Recording:
    """What was recorded of one test."""
    wav: Path
    overruns: int       # times QEMU's codec dropped its buffer


@dataclass
class Driver:
    play: Callable[[Stage], list[str | Measured]] | None = None
    judge: Callable[[list[str], Recording], list[str]] | None = None


class Recorder:
    """QEMU's sound, cut into a recording a test.

    The wav backend writes to one file, and only while a stream runs, so the
    streams follow one another in it, each with 90 ms of silence behind it.
    The file's size as a test ends falls in that silence, even short of the
    21 ms its writer may still hold."""

    def __init__(self, work: Path) -> None:
        self._work = work
        self._from = WAV_HEADER_BYTES
        self._overruns = 0
        self._cuts: list[tuple[str, int, int, int]] = []

    def cut(self, key: str) -> None:
        """Test `key` has ended: its sound is what came since the last cut."""
        to = max(self._from, (self._work / SOUND).stat().st_size)
        seen = (self._work / TRACE).read_text(errors="replace").count("hda_audio_overrun")
        self._cuts.append((key, self._from, to, seen - self._overruns))
        self._from, self._overruns = to, seen

    def recordings(self) -> dict[str, Recording]:
        """Each test's recording, a wav of its own beside the whole."""
        sound = (self._work / SOUND).read_bytes() if self._cuts else b""
        found = {}
        for key, start, end, overruns in self._cuts:
            path = self._work / f"sound.{key.replace('/', '.')}.wav"
            with wave.open(str(path), "wb") as w:
                w.setnchannels(2)
                w.setsampwidth(2)
                w.setframerate(wav_continuity.RATE_HZ)
                w.writeframes(sound[start:end])
            found[key] = Recording(path, overruns)
        return found


class Drivers:
    """One boot's drivers. `poll` is called as the serial log grows, `finish`
    once QEMU has gone."""

    def __init__(self, drivers: Mapping[str, Driver], work: Path, serial: Path) -> None:
        self._drivers = drivers
        self._work = work
        self._serial = serial
        self._read = 0
        self._suite = ""
        self._stage: Stage | None = None
        self._thread: threading.Thread | None = None
        self._recorder = Recorder(work) if (work / TRACE).exists() else None
        self._problems: dict[str, list[str]] = {}
        self._measured: dict[str, list[str]] = {}
        self._qemu: int | None = None

    @property
    def records_sound(self) -> bool:
        """Whether the machine records sound, which is cut as each test ends."""
        return self._recorder is not None

    def started(self, qemu: int) -> None:
        """The boot's QEMU is up, process `qemu`: tests begun from now see it."""
        self._qemu = qemu

    def poll(self) -> None:
        """Act on the START and verdict lines that are new in the log."""
        with open(self._serial, "rb") as f:
            f.seek(self._read)
            new = f.read()
        whole = new.rfind(b"\n") + 1
        for m in _START.finditer(new[:whole].decode("latin-1")):
            if m[1]:
                self._suite = m[1]
            elif m[3] == "START":
                self._begin(f"{self._suite}/{m[2]}", self._read + m.end())
            else:
                self._end(f"{self._suite}/{m[2]}")
        self._read += whole

    def _begin(self, key: str, at: int) -> None:
        driver = self._drivers.get(key)
        if driver is None or driver.play is None:
            return
        self._stage = Stage(self._work, self._serial, at, self._qemu)
        self._thread = threading.Thread(
            target=self._play, args=(key, driver.play, self._stage), daemon=True)
        self._thread.start()

    def _play(self, key: str, play: Callable[[Stage], list[str | Measured]], stage: Stage) -> None:
        try:
            found = play(stage)
        except (OSError, ConnectionError) as e:
            found = [f"the host's driver stopped: {e}"]
        self._problems.setdefault(key, []).extend(f for f in found if not isinstance(f, Measured))
        measured = [f.line for f in found if isinstance(f, Measured)]
        if measured:
            self._measured.setdefault(key, []).extend(measured)

    def _end(self, key: str) -> None:
        if self._recorder is not None:
            self._recorder.cut(key)
        self._join(key)

    def _join(self, key: str) -> None:
        if self._stage is None:
            return
        self._stage.over.set()
        self._thread.join(JOIN_S)
        if self._thread.is_alive():
            self._problems.setdefault(key, []).append("the host's driver never finished")
        self._stage = self._thread = None

    def finish(self, logs: Mapping[str, list[str]]) -> dict[str, list[str]]:
        """The problems by test, `suite/test`; `logs` is each test's."""
        self._join("")
        recordings = self._recorder.recordings() if self._recorder is not None else {}
        for key, recording in recordings.items():
            driver = self._drivers.get(key)
            if driver is not None and driver.judge is not None and key in logs:
                self._problems.setdefault(key, []).extend(driver.judge(logs[key], recording))
        return {key: found for key, found in self._problems.items() if found}

    def measured(self) -> dict[str, list[str]]:
        """What the drivers measured, by test; read after `finish`."""
        return dict(self._measured)


# --- suite lx ----------------------------------------------------------------

# The steps of l4test disk and bigfaults, each a line as it begins; a `beside_<kind>` step,
# the loops beside disk call <kind>, lasts until the next one begins.
_DISK_STEP = re.compile(rf"^{_OSC}l4: disk step (\S+) at \d+ ms\r?$", re.M)
_BESIDE = "beside_"


def _beside_steal(stage: Stage) -> list[str | Measured]:
    """The host's steal of the vCPU threads over each beside step: the
    guest's control slices cannot see it (suite_checks.py beside_loops).
    Nothing when the boot's QEMU is unknown or names no vCPU thread."""
    if stage.qemu is None:
        return []
    found: list[str | Measured] = []
    opened: tuple[str, dict[str, vcpu_steal.Times], float] | None = None
    at = 0
    while (m := stage.next_match(_DISK_STEP, at)) is not None:
        at = m.end()
        step = m[1]
        if opened is None and not step.startswith(_BESIDE):
            continue
        now = vcpu_steal.vcpu_times(stage.qemu), time.monotonic()
        if opened is not None:
            kind, before, since = opened
            secs = now[1] - since
            steals = vcpu_steal.steal(before, now[0], secs)
            if steals:
                found.append(Measured(vcpu_steal.steal_line(kind, steals, secs)))
        opened = (step.removeprefix(_BESIDE), *now) if step.startswith(_BESIDE) else None
    return found


# l4test's line before its first case with a gap the host judges. Each case
# first prints the guest's clock, and says later when each gap ended on it.
_GAPS_NEAR = re.compile(rf"^{_OSC}l4: clock beside lock gap .*$", re.M)
_FROM_CLOCK = re.compile(rf"^{_OSC}l4: [a-z ]+ from clock (\d+) us\r?$", re.M)
_GAP = re.compile(rf"^{_OSC}l4: (ready beside a long call|alone after the sibling left) "
                  r"gap (\d+) us to clock (\d+) us,.*$", re.M)
_LAST_GAP = "alone after the sibling left"
GAP_LOOK_S = 0.005
# A wait is counted once it ends and is seen a look later, and the clock's
# line takes time to come: what the gap's window is widened by, each way.
GAP_SLACK_S = 0.010


def gap_window(clock_us: int, came: tuple[float, float], gap_us: int, gap_end_us: int) -> tuple[float, float]:
    """The host seconds a gap of `gap_us` that ended at `gap_end_us` on the
    guest's clock can have spanned, and GAP_SLACK_S each way. The line
    that gave `clock_us` came between the two host seconds of `came`."""
    end = (gap_end_us - clock_us) / 1e6
    return came[0] + end - gap_us / 1e6 - GAP_SLACK_S, came[1] + end + GAP_SLACK_S


def _gap_windows(text: str, clocks: list[tuple[int, tuple[float, float]]]) -> dict[str, tuple[float, float]]:
    """The window of each gap in `text`, by its row, each placed by the last
    of `clocks` (a clock line's us, and when it came) before the gap's end."""
    windows = {}
    for m in _GAP.finditer(text):
        row, gap_us, end_us = m[1], int(m[2]), int(m[3])
        before = [clock for clock in clocks if clock[0] <= end_us]
        if before:
            windows[row] = gap_window(*before[-1], gap_us, end_us)
    return windows


def _threads_steal(stage: Stage) -> list[str | Measured]:
    """The host's steal at each gap of l4test that the guest cannot tell from
    a wait of its own (suite_checks.py threads_gaps). Nothing when the
    boot's QEMU is unknown, names no vCPU thread or a clock's line was there
    before the first look: the gaps are then judged whole."""
    if stage.qemu is None or stage.next_match(_GAPS_NEAR, 0) is None:
        return []
    samples: list[tuple[float, dict[str, vcpu_steal.Times]]] = []
    clocks: list[tuple[int, tuple[float, float]]] = []
    last_look: float | None = None
    while True:
        ended = stage.over.is_set()
        look = time.monotonic()
        text = stage.text()
        seen = time.monotonic()
        samples.append((seen, vcpu_steal.vcpu_times(stage.qemu)))
        for m in list(_FROM_CLOCK.finditer(text))[len(clocks):]:
            if last_look is None:
                return []
            clocks.append((int(m[1]), (last_look, seen)))
        windows = _gap_windows(text, clocks)
        if ended or (_LAST_GAP in windows and seen > windows[_LAST_GAP][1]):
            break
        last_look = look
        stage.sleep(GAP_LOOK_S)
    found: list[str | Measured] = []
    for row, window in windows.items():
        most = vcpu_steal.most_waited(samples, *window)
        if most is not None:
            thread, steal_us = most
            found.append(Measured(vcpu_steal.gap_line(row, steal_us, thread, round((window[1] - window[0]) * 1000))))
    return found


# --- suite prismd ----------------------------------------------------------

AUDIO_FIXTURES = PROJECTS / "audio" / "test" / "fixtures"
RICHTEXT_FIXTURES = PROJECTS / "richtext" / "test" / "fixtures"
SAMPLE_PNG = PROJECTS / "indium" / "assets" / "imgview-sample.png"

TRACK_RATE = 44100
# jamz-window's first track lasts past the 2 s its driver waits to ask for
# the window's tree; the playlist's need not.
WINDOW_FRAMES = TRACK_RATE * 5
PLAYLIST_FRAMES = TRACK_RATE
# FFmpeg's MP3 decode may differ from jamz's by a rounding step.
MP3_MAX_DIFF = 1
SHOT_EVERY_S = 0.5


def _s16(samples: list[int]) -> bytes:
    return struct.pack(f"<{len(samples)}h", *samples)


def prismd_image(work: Path) -> list[str]:
    """Write suite prismd's fixtures into `work`: the image's files, and the
    references `judge` compares a recording with. Returns the --file
    arguments."""
    (work / "clip.avi").write_bytes(vidz_clip.make_avi())
    flac = jamz_reference.read_wav((AUDIO_FIXTURES / "flac_l5_stereo16.wav").read_bytes())
    for name, frames in (("window", WINDOW_FRAMES), ("playlist", PLAYLIST_FRAMES)):
        left, right = jamz_reference.signal(TRACK_RATE, frames)
        jamz_reference.write_wav(str(work / f"{name}.wav"), TRACK_RATE, left, right)
        # The FLAC's source PCM: the encode is lossless.
        (work / f"{name}.s16").write_bytes(
            _s16(jamz_reference.resample(left, right, TRACK_RATE)
                 + jamz_reference.resample(flac[1], flac[2], flac[0])))
    (work / "playlist.m3u").write_text("/test/jamz/short/one.wav\n/test/jamz/two.flac\n")
    (work / "mp3.m3u").write_text("/test/jamz/song.mp3\n")
    files = {
        work / "clip.avi": "/test/vidz/clip.avi",
        work / "window.wav": "/test/jamz/one.wav",
        work / "playlist.wav": "/test/jamz/short/one.wav",
        work / "playlist.m3u": "/test/jamz/playlist.m3u",
        work / "mp3.m3u": "/test/jamz/mp3.m3u",
        AUDIO_FIXTURES / "flac_l5_stereo16.flac": "/test/jamz/two.flac",
        AUDIO_FIXTURES / "l3_48k_320.mp3": "/test/jamz/song.mp3",
        SAMPLE_PNG: "/share/indium/imgview-sample.png",
        RICHTEXT_FIXTURES / "boot_note.md": "/test/richtext/note.md",
    }
    return [word for src, dest in files.items() for word in ("--file", f"{src}:{dest}")]


def sound_problems(recording: Recording, reference: Path, max_diff: int) -> list[str]:
    """How the recording differs from `reference`, raw s16le stereo PCM."""
    try:
        capture = wav_continuity.read_wav(recording.wav.read_bytes())
    except (OSError, wav_continuity.WavError) as e:
        return [f"{recording.wav.name}: {e}"]
    left, right = wav_continuity.read_s16_stereo(reference.read_bytes())
    verdict = wav_continuity.Verdict()
    wav_continuity.check_match(capture, left, right, max_diff, verdict)
    problems = [f"sound: {f}" for f in verdict.findings]
    if verdict.breaks > len(verdict.findings):
        problems.append(f"sound: {verdict.breaks - len(verdict.findings)} more")
    if recording.overruns:
        problems.append(f"QEMU's codec dropped its buffer {recording.overruns} times")
    return problems


def _plays(reference: str, max_diff: int = 0) -> Callable[[list[str], Recording], list[str]]:
    return lambda _log, rec: sound_problems(rec, rec.wav.parent / reference, max_diff)


def _imgview_play(stage: Stage) -> list[str]:
    """Look for the sample's pixels once imgview says it shows them, then
    close the window."""
    if not stage.wait_for(imgview_screen.READY):
        return [f"no {imgview_screen.READY!r}"]
    qmp = stage.qmp()
    shot = stage.work / "imgview.ppm"
    seen = 0
    while seen < imgview_screen.SAMPLE_PIXELS and not stage.over.is_set():
        qmp.call("screendump", filename=str(shot))
        _, _, rgb = fbcon_screen.read_ppm(shot.read_bytes())
        seen = imgview_screen.sample_pixels(rgb)
        stage.sleep(SHOT_EVERY_S)
    fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys("esc"))
    if seen < imgview_screen.SAMPLE_PIXELS:
        return [f"the sample picture never showed: {seen} of its pixels on screen"]
    return []


def _richtext_play(stage: Stage) -> list[str]:
    if not stage.wait_for(richtext_keys.READY):
        return [f"no {richtext_keys.READY!r}"]
    stage.sleep(richtext_keys.SETTLE_S)
    fbcon_screen.send_keys(stage.qmp(), fbcon_screen.parse_keys(richtext_keys.EDIT))
    return []


def _richtext_judge(log: list[str], _rec: Recording) -> list[str]:
    saved = richtext_keys.saved_text("\n".join(log) + "\n")
    if saved is None:
        return ["the log holds no saved file"]
    want = (RICHTEXT_FIXTURES / "boot_note.expected.md").read_text()
    return [] if saved == want else [f"saved {saved!r}, not boot_note.expected.md"]


def _window_play(stage: Stage) -> list[str]:
    """Ask jamz-window for its accessibility tree while track 0 plays, and
    close it once the playlist has been heard."""
    qmp = stage.qmp()
    for line, delay, keys in ((jamz_window.PLAYING, jamz_window.DESCRIBE_AFTER_S, "ctrl-d"),
                              (jamz_window.ENDED, jamz_window.PLAYOUT_S, "esc")):
        if not stage.wait_for(line):
            return [f"no {line.strip()!r}, so {keys} was never typed"]
        stage.sleep(delay)
        fbcon_screen.send_keys(qmp, fbcon_screen.parse_keys(keys))
    return []


def _window_judge(log: list[str], rec: Recording) -> list[str]:
    tree = jamz_window.read_tree("\n".join(log))
    return ([f"the window's tree: {p}" for p in jamz_window.tree_problems(tree, "one")]
            + sound_problems(rec, rec.wav.parent / "window.s16", 0))


def _vidz_judge(log: list[str], rec: Recording) -> list[str]:
    serial = rec.wav.with_suffix(".serial")
    serial.write_text("\n".join(log) + "\n")
    said = io.StringIO()
    with contextlib.redirect_stdout(said):
        rc = vidz_clip.check(str(serial), str(rec.wav))
    return [line for line in said.getvalue().splitlines() if "FAIL" in line] if rc else []


DRIVERS: dict[str, Driver] = {
    "lx/disk1": Driver(_beside_steal),
    "lx/disk4": Driver(_beside_steal),
    "lx/faults1": Driver(_beside_steal),
    "lx/faults4": Driver(_beside_steal),
    "lx/threads": Driver(_threads_steal),
    "prismd/jamz-mp3": Driver(judge=lambda _log, rec: sound_problems(
        rec, AUDIO_FIXTURES / "l3_48k_320.s16", MP3_MAX_DIFF)),
    "prismd/imgview": Driver(_imgview_play),
    "prismd/jamz-playlist": Driver(judge=_plays("playlist.s16")),
    "prismd/richtext": Driver(_richtext_play, _richtext_judge),
    "prismd/vidz": Driver(judge=_vidz_judge),
    "prismd/jamz-window": Driver(_window_play, _window_judge),
}


def main(argv: list[str]) -> int:
    if len(argv) == 3 and argv[1] == "prismd-image":
        print("\n".join(prismd_image(Path(argv[2]))))
        return 0
    print(__doc__, file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
