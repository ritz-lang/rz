# rzsh_prompt.sh - rzsh's prompt as a pattern, for the boot tests' screen
# and serial matchers (fbcon_screen.py's --send/--expect; Python re syntax).
#
# Source it, then anchor the pattern at a line's start: '(?m)^'"$RZSH_PROMPT".
# The prompt is the working directory ("~" for HOME, "~/sub" below it, "?"
# when it can't be read), then "> ": `/> `, `~> `, `/tmp> `. It changes with
# `cd` and differs by boot, so the pattern takes any directory. A decoded
# screen drops trailing blanks, so a bare prompt line reads `/>`.
# shell_session.py's PROMPT is the same rule for a serial byte stream.
RZSH_PROMPT='(?:~|/|\?)[^\s>]*>'
