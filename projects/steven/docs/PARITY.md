# Steven and Claude Code, side by side

What of Claude Code's surface Steven has, what it does differently on
purpose, and what it lacks. "Live" means checked against the Anthropic
API with a real account, beyond the scripted tests every row has.

## Tools

| Claude Code | Steven | Notes |
|---|---|---|
| Read (text, images, PDFs, notebooks, offset/limit, pages) | yes, live | `cat -n` numbering, 2000-line default, 256 KiB cap; a notebook cell by cell, with its outputs; `pages` sends a PDF cut to at most 20 pages (an incremental update whose page tree holds only those) rather than pages rendered as images |
| Write, Edit, MultiEdit | yes, live | read-before-write, all-or-nothing MultiEdit |
| NotebookEdit | yes, live | replace, insert, delete by cell id |
| Glob, Grep | yes, live | Grep's output modes, context, types, multiline, head_limit |
| Bash, BashOutput, KillShell | yes, live | background shells, 2-10 min timeouts, 30000-byte cap |
| TodoWrite | yes, live | drawn on the screen |
| WebFetch | yes, live | grab and tempest's text dump, with the page title |
| WebSearch | yes, live, with a Claude model | the API's `web_search` server tool; another server's models are not offered it |
| Task | yes, live | general-purpose and custom subagents, under the session's rules, sandbox and granted directories, with its MCP tools (an agent's `tools:` list narrows those too) and its `/rewind` checkpoints; Task calls in one reply run at the same time, up to 8 |
| AskUserQuestion | yes, live | the TUI's picker, or a line from a pipe |
| ExitPlanMode | yes, live | approval leaves plan mode |
| Skill | yes, live | |
| ListMcpResourcesTool, ReadMcpResourceTool | yes, live | |
| `mcp__server__tool` | yes, live | stdio, HTTP and SSE servers |

## The prompt

| Claude Code | Steven |
|---|---|
| `!command` | yes, live: runs through Bash, output held for the next prompt |
| `#note` | yes, live: added to the workspace's CLAUDE.md and the system prompt |
| `@path` | yes, live: the file's text attached |
| Esc interrupts a turn | yes, live: Esc or Ctrl-C; the reply in flight is dropped, tool results kept |
| Slash commands from `.claude/commands` | yes, with `$ARGUMENTS` |
| `/mcp__server__prompt` | yes, live against the official SDK |

## Built-in slash commands

| Have | Live |
|---|---|
| `/help` `/clear` `/compact` `/plan` `/skills` `/exit` | yes |
| `/model` `/cost` `/memory` `/mcp` | yes |
| `/init` | yes (the prompt) |
| `/review`, `/pr-comments` | scripted (prompts that drive `gh` through Bash) |
| `/status` `/permissions` `/hooks` `/agents` `/add-dir` `/export` | scripted |
| `/resume` | live: the last sessions in the workspace, newest first, taken up by number or id |
| `/rewind` | live: back to before a prompt, the conversation and the files the write tools changed, or either alone |
| `/config` | live: the settings in use; `/config set KEY VALUE` keeps one in the user's settings |
| `/doctor` | scripted: the account, the directories, each settings file, the MCP servers and the programs Steven uses |
| `/login FILE`, `/logout` | scripted: the token is kept in the config directory, owner-only |
| `/bug TEXT` | scripted: a report with the conversation, the token redacted, written owner-only to the config directory (Steven has no server to send it to) |
| `/vim` | scripted: normal and insert modes; h l 0 $ w b, x X dw dd D, i a I A |
| `/output-style` | live: default, Explanatory, Learning and the workspace's or user's `output-styles/*.md`; kept in the local settings |
| `/statusline` | live: the model designs and tries a command; Steven keeps it in the user's settings and uses it at once |
| `/plugin` | live: list, install, uninstall, enable, disable, `marketplace add\|list` |
| `/terminal-setup` | lists the prompt's keys: Steven's prompt needs no terminal setup |

## Command line

| Claude Code | Steven |
|---|---|
| `-p` / `--print`, piped stdin | yes, live |
| `--output-format text\|json\|stream-json` | yes, live; stream lines carry `session_id` and a subagent's `parent_tool_use_id` |
| `--model`, `--max-turns` | yes |
| `--continue`, `--resume ID` | yes |
| `--allowedTools`, `--disallowedTools` | yes, both spellings |
| `--permission-mode default\|acceptEdits\|plan\|bypassPermissions` | yes |
| `--dangerously-skip-permissions` | yes |
| `--system-prompt`, `--append-system-prompt` | yes |
| `--mcp-config FILE` | yes |
| `--add-dir DIR` | yes |
| `--input-format stream-json` | yes, live: a turn per user message; the transcript is saved before each result; control requests answered |
| `--fallback-model MODEL` | yes, under `-p`: an overloaded (529) call is sent once more to MODEL |
| `--settings FILE\|JSON`, `--verbose` | yes; `--verbose` reports each tool call on stderr under `-p` |
| The SDK's control protocol | yes, live: `interrupt` stops the turn, `set_model` and `set_permission_mode` change the session, `initialize` answers with the commands (each skill, with its `source`), others answer success |
| `--permission-prompt-tool stdio\|mcp__server__tool` | yes, live for stdio: a call a rule asks about is put to the caller as `can_use_tool`, or to the MCP tool |
| `--replay-user-messages` | yes |
| `--plugin-dir DIR` | yes |

## Settings, context and extensions

| Claude Code | Steven |
|---|---|
| CLAUDE.md, CLAUDE.local.md, `.claude/CLAUDE.md`, the user's, up the tree | yes, and AGENTS.md where there is no CLAUDE.md |
| `@imports` in instruction files | yes, five deep |
| settings.json `permissions` allow, ask, deny | yes, from the user's, the project's and the local file; a repository's needs trust |
| Hooks: PreToolUse, PostToolUse, UserPromptSubmit, Stop, SubagentStop, SessionStart, SessionEnd, PreCompact, Notification | yes; Notification fires before a permission prompt, not on idle |
| Skills | yes, from `.claude/skills`, `.steven/skills`, the config directory and the share |
| Custom subagents in `.claude/agents` | yes, live: tools, model and prompt |
| `.mcp.json` and the user's MCP config | yes; a project's servers need approval |
| MCP tools, resources and prompts | yes |
| Prompt caching, auto-compaction near the window's end | yes |
| Transcripts, resumable | yes |
| Plugins: commands, skills, agents, hooks and MCP servers, `${CLAUDE_PLUGIN_ROOT}` | yes, live, from the config directory when `enabledPlugins` names them, and `--plugin-dir` |
| Marketplaces | yes, live: a directory or git repository with `.claude-plugin/marketplace.json`; `/plugin install NAME@MARKETPLACE` |
| Output styles (`outputStyle`) | yes, live |
| A custom status line (`statusLine`) | yes, live: the command's first line, refreshed after each turn |
| `/rewind` checkpoints | yes, live: each file a write tool changes is kept as it was before the prompt |
| `@image.png`, `@file.pdf`, Ctrl-V image paste | yes, live for `@`: sent as image and document blocks; Ctrl-V reads the clipboard with `wl-paste` or `xclip` |
| `ANTHROPIC_BASE_URL` | yes: an `https://host[:port]` origin, with at most a trailing `/`, used for the TLS name, the Host header and the lookup (none for an IP literal); a path or a bad port is refused. The certificate is checked against `SSL_CERT_FILE` when that is set. An `http://` origin is taken only on this machine (`localhost` or a loopback address), and not on Harland. With the variable set, a model may have any name |
| `ANTHROPIC_AUTH_TOKEN` | yes: the bearer in place of the account's token. The account's token is never sent over `http://`: there, with this unset, no bearer is sent |
| `ANTHROPIC_MODEL`, `ANTHROPIC_DEFAULT_OPUS_MODEL` (`SONNET`, `FABLE`, `HAIKU`) | yes: the model when `--model` is absent, and what each alias sends |
| Sandboxed Bash (`sandbox.enabled`, `sandbox.network`) | yes, live, on Linux with `bwrap`: the filesystem read-only but for the workspace, granted directories and a private /tmp; the network cut off when asked. With no `bwrap` a sandboxed Bash call is refused, so on Harland leave it off: there the service's own namespace confines steven |

A repository's own settings file can tighten the sandbox but not loosen
it, and cannot set a status line command or enable plugins: those run
code, so they come from the user's settings only.

## Different on purpose

- **Approval.** Reads may go anywhere. Writes inside the workspace and Bash
  run without asking. A write outside the workspace asks (yes, no, or
  always for that directory) and is refused under `-p`. Claude Code asks
  before edits and commands by default, so here `acceptEdits` is the same
  as `default`. `plan` and `bypassPermissions` behave as Claude Code's do,
  and settings rules can still ask for or deny any tool.
- **Where the binary runs.** Steven runs on Linux and on Harland, where
  Bash is rzsh: lists, pipes, redirection, `$(...)`, `while`, `until` and
  `if`, but no `for` or globbing.
