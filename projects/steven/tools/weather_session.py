#!/usr/bin/env python3
"""Write the scripted steven session that builds the weather app.

The session is what a model does when asked to "make an app that grabs the
weather" on Indium, as a fixed list of Messages replies for
`steven --scripted`: fetch the harland-app skill, `rz new weather`, read
the src/main.ritz it made (Write, like Claude Code's, refuses to replace a
file the session has not read), write it with a mistake a Rust habit makes
(`&opts` for `@opts`),
build and fail, fix it with `edit`, build again, and run the app against
SERVICE. The program is the one in the harland-app skill, so the session
builds exactly what the skill teaches.

    replies.json   the replies, a JSON array of Messages bodies
    input.txt      the user's lines: the request, then the end of input

Usage: weather_session.py --out DIR [--service URL] [--place NAME] [--build-timeout S]
Exit: 0 written; 1 the skill has no ritz block, or the mistake is not in it.
"""

import argparse
import json
import re
import sys
from pathlib import Path

STEVEN_DIR = Path(__file__).resolve().parent.parent
SKILL = STEVEN_DIR / "share" / "skills" / "harland-app" / "SKILL.md"

APP = "weather"
MAIN = f"{APP}/src/main.ritz"
RIGHT = "@opts"
WRONG = "&opts"
REQUEST = "make an app that grabs the weather"
DONE = "WEATHER_SESSION_DONE: weather builds and prints the weather."


def program(skill_text: str) -> str | None:
    """The skill's ritz block, or None when it has none."""
    m = re.search(r"```ritz\n(.*?)```", skill_text, re.S)
    return m.group(1) if m else None


def tool_use(n: int, name: str, tool_input: dict) -> str:
    return json.dumps({
        "content": [{"type": "tool_use", "id": f"toolu_{n:02d}", "name": name, "input": tool_input}],
        "stop_reason": "tool_use",
    })


def replies(source: str, service: str, place: str, build_timeout_s: int) -> list[str]:
    broken = source.replace(RIGHT, WRONG, 1)
    timeout_ms = build_timeout_s * 1000
    steps = [
        ("Skill", {"skill": "harland-app"}),
        ("Bash", {"command": f"rz new {APP}", "description": "Make the project"}),
        ("Read", {"file_path": MAIN}),
        ("Write", {"file_path": MAIN, "content": broken}),
        ("Bash", {"command": f"cd {APP}; rz build", "timeout": timeout_ms}),
        ("Edit", {"file_path": MAIN, "old_string": WRONG, "new_string": RIGHT}),
        ("Bash", {"command": f"cd {APP}; rz build", "timeout": timeout_ms}),
        ("Bash", {"command": f"cd {APP}; rz run -- {place} {service}", "timeout": timeout_ms}),
    ]
    out = [tool_use(i + 1, name, tool_input) for i, (name, tool_input) in enumerate(steps)]
    out.append(json.dumps({"content": [{"type": "text", "text": DONE}], "stop_reason": "end_turn"}))
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--service", default="http://10.0.2.100/",
                        help="the weather server the app asks (default: the Prism stage's)")
    parser.add_argument("--place", default="Ritzville")
    parser.add_argument("--build-timeout", type=int, default=600,
                        help="each build's and the run's timeout_s: the first build compiles "
                             "grab, http, cryptosec and libnet too (default 600)")
    args = parser.parse_args()
    source = program(SKILL.read_text())
    if source is None or RIGHT not in source:
        print(f"weather_session: {SKILL} has no ritz block using {RIGHT}", file=sys.stderr)
        return 1
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "replies.json").write_text(json.dumps(replies(source, args.service, args.place, args.build_timeout), indent=1) + "\n")
    (args.out / "input.txt").write_text(REQUEST + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
