# ritz-review triage: 0080b71ccc6aa193d2ec2b44768022e0597f7c3e..HEAD

55 files changed, 44 of them `.ritz` (+1939 -248 lines of Ritz).
  M projects/authd/lib/account.ritz (+1 -0)
  M projects/authd/lib/authd.ritz (+13 -2)
  M projects/authd/lib/callers.ritz (+18 -12)
  A projects/authd/lib/console_elevation.ritz (+428 -0)
  A projects/authd/lib/console_io.ritz (+97 -0)
  M projects/authd/lib/elevate.ritz (+28 -0)
  A projects/authd/lib/elevate_audit.ritz (+129 -0)
  M projects/authd/lib/seat.ritz (+5 -2)
  A projects/authd/lib/secret_line.ritz (+79 -0)
  M projects/authd/lib/session_host.ritz (+13 -1)
  M projects/authd/lib/store.ritz (+28 -7)
  M projects/authd/lib/svcd_line.ritz (+5 -4)
  M projects/authd/src/daemon.ritz (+55 -23)
  M projects/authd/test/test_authd.ritz (+1 -0)
  M projects/authd/test/test_callers.ritz (+24 -3)
  A projects/authd/test/test_console_elevation.ritz (+445 -0)
  M projects/authd/test/test_elevate.ritz (+15 -1)
  A projects/authd/test/test_secret_line.ritz (+72 -0)
  M projects/authd/test/test_store.ritz (+51 -5)
  M projects/authd/test/test_tool.ritz (+1 -1)
  M projects/harland/docs/KERNEL_CONTRACT.md (+20 -0)
  M projects/harland/docs/SUPERVISOR.md (+12 -5)
  M projects/harland/docs/USERS.md (+3 -1)
  M projects/harland/kernel/src/cap/table.ritz (+5 -3)
  M projects/harland/kernel/src/cap/types.ritz (+3 -1)
  M projects/harland/kernel/src/syscall/runtime/entry.ritz (+2 -1)
  M projects/harland/kernel/src/syscall/runtime/file.ritz (+24 -4)
  M projects/harland/kernel/src/tty/console.ritz (+30 -6)
  A projects/harland/kernel/src/tty/hold.ritz (+51 -0)
  M projects/harland/kernel/src/tty/ldisc.ritz (+24 -3)
  A projects/harland/test/test_tty_hold.ritz (+148 -0)
  M projects/harland/tools/login_session.py (+79 -2)
  M projects/harland/tools/test_login_boot.sh (+21 -4)
  M projects/indium/docs/FIRST_BOOT.md (+2 -1)
  M projects/indium/src/init_login.ritz (+16 -4)
  M projects/lx/lib/ident.ritz (+7 -4)
  M projects/lx/test/test_ident.ritz (+1 -1)
  M projects/prism/docs/ELEVATION.md (+41 -5)
  M projects/prism/src/broker/audit.ritz (+5 -126)
  M projects/prism/src/broker/elevate.ritz (+5 -25)
  M projects/prism/src/prism_sudo.ritz (+4 -3)
  M projects/prism/src/protocol/elevate.ritz (+1 -1)
  M projects/prism/src/sudo/run.ritz (+11 -1)
  M projects/prism/src/sudo/system.ritz (+16 -2)
  M projects/prism/test/test_broker_audit.ritz (+2 -0)
  M projects/prism/test/test_sudo.ritz (+11 -2)
  M projects/ritz/docs/STDLIB_REFERENCE.md (+34 -0)
  M projects/ritz/ritz0/tests/test_harland_syscall_dispatch.py (+2 -2)
  M projects/ritz/ritz0/tests/test_harland_syscall_runtime.py (+4 -2)
  M projects/ritz/ritzlib/README.md (+1 -0)
  A projects/ritz/ritzlib/console_hold.ritz (+42 -0)
  M projects/ritz/ritzlib/harland/abi.ritz (+1 -0)
  M projects/ritz/ritzlib/harland/syscall_table.ritz (+1 -0)
  M projects/ritz/ritzlib/sys.ritz (+6 -0)
  A projects/ritz/ritzlib/tests/test_console_hold.ritz (+15 -0)

`c"` literals: 0 added, 0 removed.

Comments (REVIEW.md B5, C11): read these files' comments as a whole.
  projects/authd/lib/callers.ritz: 8 comment lines and 1 trailing remarks for 10 lines of code: more comment than the code can need
  projects/harland/kernel/src/tty/hold.ritz: 16 comment lines and 1 trailing remarks for 25 lines of code: more comment than the code can need
  projects/ritz/ritzlib/console_hold.ritz: 15 comment lines and 0 trailing remarks for 18 lines of code: more comment than the code can need

## Leads

Places to look, not findings: confirm each by reading the code, and read past them.
  E8   projects/authd/lib/authd.ritz: 508 lines and growing: split before 500 when the parts can be named (S-ORG-3)
  C13  projects/authd/lib/callers.ritz:6: a line of 118 characters (S-FMT-3: 100)  |  # for the elevations its sessions ask for (lib/console_eleva...
  C6   projects/authd/lib/callers.ritz:53: is_some/is_none/is_ok/is_err: is a `match`, `?` or unwrap_or meant?  |  if self.seat.is_some() and service == self.seat.unwrap_or(0)
  C6   projects/authd/lib/callers.ritz:55: is_some/is_none/is_ok/is_err: is a `match`, `?` or unwrap_or meant?  |  if self.elevate.is_some() and service == self.elevate.unwrap_or(0)
  C13  projects/authd/lib/console_elevation.ritz:35: a line of 101 characters (S-FMT-3: 100)  |  import lib.elevate_audit { AuditEvent, AuditWhat, AuditWho, ...
  C6   projects/authd/lib/console_elevation.ritz:146: is_some/is_none/is_ok/is_err: is a `match`, `?` or unwrap_or meant?  |  self.prompt.is_some()
  C4   projects/authd/lib/console_elevation.ritz:157: an index `while`: `for i in 0..n` or `for x in xs`?  |  while i < self.leases.len()
  C6   projects/authd/lib/console_elevation.ritz:159: is_some/is_none/is_ok/is_err: is a `match`, `?` or unwrap_or meant?  |  if lease.expires_ms.is_none() and lease.asking.line.packed() == line.packed()
  C4   projects/authd/lib/console_elevation.ritz:172: an index `while`: `for i in 0..n` or `for x in xs`?  |  while i < self.leases.len()
  C4   projects/authd/lib/console_elevation.ritz:181: an index `while`: `for i in 0..n` or `for x in xs`?  |  while i < self.leases.len()
  C6   projects/authd/lib/console_elevation.ritz:207: is_some/is_none/is_ok/is_err: is a `match`, `?` or unwrap_or meant?  |  if self.io.hold().is_err()
  C6   projects/authd/lib/console_elevation.ritz:226: is_some/is_none/is_ok/is_err: is a `match`, `?` or unwrap_or meant?  |  if prompt.is_some()
  C6   projects/authd/lib/console_elevation.ritz:262: is_some/is_none/is_ok/is_err: is a `match`, `?` or unwrap_or meant?  |  if self.io.answer(line, answer).is_err()
  P1   projects/authd/lib/console_elevation.ritz:297: an allocation or copy: is it per item, or only to pass a value along?  |  let user: String = account.name.clone()
  P1   projects/authd/lib/console_elevation.ritz:313: an allocation or copy: is it per item, or only to pass a value along?  |  reason: string_from(request.reason),
  D5   projects/authd/lib/console_elevation.ritz:348: `log_request`: nesting 8 deep: name the split
  B5   projects/authd/lib/elevate_audit.ritz:7: comment carries commented-out code?: the commit message has it  |  #         scope="" rights=0x4002 lifetime=once
  C13  projects/authd/lib/elevate_audit.ritz:63: a line of 103 characters (S-FMT-3: 100)  |  app: StrView                # the registry id of the request...
  C13  projects/authd/lib/session_host.ritz:45: a line of 108 characters (S-FMT-3: 100)  |  import ritzlib.cap { CAP_RIGHT_CONNECT, CAP_RIGHT_INHERIT, C...
  B1   projects/authd/lib/session_host.ritz:359: `pub fn offer_elevation`: no test file names it
  D5   projects/authd/lib/session_host.ritz:499: `spawn_session`: complexity 33: name the split
  D5   projects/authd/lib/store.ritz:387: `parse_account`: complexity 39: name the split
  C13  projects/authd/lib/svcd_line.ritz:14: a line of 104 characters (S-FMT-3: 100)  |  CAP_RIGHT_CONNECT, CAP_RIGHT_GRANT, CAP_RIGHT_INHERIT, CAP_R...
  C13  projects/authd/src/daemon.ritz:55: a line of 101 characters (S-FMT-3: 100)  |  import lib.seat { AUTHD_SEED_CHANNEL, AUTHD_SEED_ELEVATE, AU...
  C13  projects/authd/test/test_store.ritz:429: a line of 102 characters (S-FMT-3: 100)  |  format_into(@&text, "a\t1000\t/home/a\t-\t{hash.as_view()}\t...
  C13  projects/authd/test/test_store.ritz:437: a line of 101 characters (S-FMT-3: 100)  |  assert store.render().as_view().eq(with_password_field(field...
  E8   projects/harland/kernel/src/cap/table.ritz: 947 lines and growing: split before 500 when the parts can be named (S-ORG-3)
  C13  projects/harland/kernel/src/syscall/runtime/entry.ritz:34: a line of 812 characters (S-FMT-3: 100)  |  import syscall.runtime.file { sys_read_handler, sys_read_now...
  D5   projects/harland/kernel/src/syscall/runtime/entry.ritz:200: `syscall_table_init`: 183 lines: name the split
  E8   projects/harland/kernel/src/syscall/runtime/file.ritz: 727 lines and growing: split before 500 when the parts can be named (S-ORG-3)
  C13  projects/harland/kernel/src/syscall/runtime/file.ritz:14: a line of 187 characters (S-FMT-3: 100)  |  import tty.console { tty_console_read, tty_console_read_now,...
  A10  projects/harland/kernel/src/syscall/runtime/file.ritz:892: a raw syscall in app code: the ritzlib wrapper  |  pub fn sys_tty_hold_handler(rdi: u64, rsi: u64, rdx: u64, r10: u64) -> i64
  B5   projects/harland/kernel/src/tty/console.ritz:293: comment carries the change's story: the commit message has it  |  # unechoed (`on`), or no longer does (tty/hold.ritz).
  B1   projects/harland/kernel/src/tty/console.ritz:294: `pub fn tty_console_hold`: no test file names it
  D5   projects/prism/src/broker/elevate.ritz:460: `grant_active`: nesting 11 deep: name the split
  C13  projects/prism/src/prism_sudo.ritz:31: a line of 103 characters (S-FMT-3: 100)  |  eprint("sudo: this program may not ask for capabilities: it ...
  C13  projects/prism/src/sudo/system.ritz:2: a line of 122 characters (S-FMT-3: 100)  |  # `sudo` was seeded with or, on the text console, a connecti...
  C6   projects/prism/src/sudo/system.ritz:36: is_some/is_none/is_ok/is_err: is a `match`, `?` or unwrap_or meant?  |  if env_get(ELEVATE_SEED_VAR).is_some()
  B5   projects/ritz/ritzlib/console_hold.ritz:9: comment carries commented-out code?: the commit message has it  |  #     let hold: ConsoleHold = console_hold(@fd_stdin())?
  E8   projects/ritz/ritzlib/sys.ritz: 1702 lines and growing: a finding by default past 1500

## Load

`projects/ritz/docs/REVIEW.md`, `.claude/rules/ritz.md`, and of the rule book only:
  .claude/skills/ritz/design.md
  .claude/skills/ritz/types.md
  .claude/skills/ritz/errors.md
  .claude/skills/ritz/numbers.md
  .claude/skills/ritz/safety.md
  .claude/skills/ritz/performance.md
  .claude/skills/ritz/syntax.md
  .claude/rules/ritz-tests.md
  .claude/rules/ritzlib.md
  .claude/rules/ritz-freestanding.md
