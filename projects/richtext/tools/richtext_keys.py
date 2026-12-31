"""The keys richtext's two boot tests type, and what the first one saved.

suite_drivers.py (projects/harland/tools) waits for richtext_boot's READY
line, then types EDIT: down to the paragraph, End, " Bold me", Left into
"me", Ctrl+B; Home, Ctrl+I on "Plain"; six Rights, Ctrl+U on "text"; down to
"Section", Ctrl+2; down to the bullet item, End, Enter, "two", Ctrl+B,
Ctrl+Z; Ctrl+S, Escape. test_app.ritz's
test_the_boot_gate_edit_saves_the_expected_markdown is the same edit on the
host.

prism_m1.py (projects/indium/tools) starts richtext from prism-wm's launcher,
on an empty untitled document. It types COMPOSE, which makes the same blocks
as boot_note.md but for the bullet, a paragraph here because no key makes a
list, then EDIT. The file saved is launcher_note.expected.md; test_app.ritz's
test_the_launcher_gate_edit_saves_the_expected_markdown is its host twin.
"""

from __future__ import annotations

READY = "richtext_boot: ready"
BEGIN = "richtext_boot: saved file begins\n"
END = "richtext_boot: saved file ends"
COMPOSE = " ".join([
    "shift-n o t e s ctrl-1 ret",                       # "Notes" as H1
    "shift-p l a i n spc t e x t spc h e r e dot ret",
    "shift-s e c t i o n ret",
    "o n e",
    "up up up",                                         # to "Notes", where EDIT starts
])
EDIT = " ".join([
    "down end spc shift-b o l d spc m e left ctrl-b",   # bold "me"
    "home ctrl-i",                                      # italic "Plain"
    "right right right right right right ctrl-u",       # underline "text"
    "down ctrl-2",                                      # "Section" as H2
    "down end ret t w o",                               # the list goes on
    "ctrl-b ctrl-z",                                    # an edit undone
    "ctrl-s esc",
])
SETTLE_S = 1.0        # after the ready line, for the first frame to map


def saved_text(log: str) -> str | None:
    """The file richtext_boot printed between its markers; None for none."""
    start = log.find(BEGIN)
    end = log.find(END, start + len(BEGIN)) if start >= 0 else -1
    if start < 0 or end < 0:
        return None
    return log[start + len(BEGIN):end]
