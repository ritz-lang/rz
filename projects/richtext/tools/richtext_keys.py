"""The richtext boot test's edit and what it saved.

suite_drivers.py (projects/harland/tools) waits for richtext_boot's READY
line, then types EDIT: down to the paragraph, End, " Bold me", Left into
"me", Ctrl+B; Home, Ctrl+I on "Plain"; six Rights, Ctrl+U on "text"; down to
"Section", Ctrl+2; down to the bullet item, End, Enter, "two", Ctrl+B,
Ctrl+Z; Ctrl+S, Escape. test_app.ritz's
test_the_boot_gate_edit_saves_the_expected_markdown is the same edit on the
host.
"""

from __future__ import annotations

READY = "richtext_boot: ready"
BEGIN = "richtext_boot: saved file begins\n"
END = "richtext_boot: saved file ends"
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
