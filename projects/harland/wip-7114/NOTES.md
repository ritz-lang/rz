Scripts and notes for the room; this commit is dropped before the REAP.

State: HEAD^ (7833f8eca) is the finished car, on 477818035 (#7252 on #7108's
94ad493c0). Smoke ran on dc7120ce5: all EXIT=0 but pkg:rz (a stale
deps_env_corpus.json, regenerated in 7833f8eca, the only difference). On
7833f8eca: ./rz test rz 0, login boot 0 (297 PASS), svcd boot 0. The user
services boot last passed (104 PASS, twice) before the final squash.

Next:
1. `git reset --hard HEAD^` (drops this commit); copy these scripts to $TMPDIR
   first. Rebase only if rz says so (#7108 is now f48e66e89).
2. Smoke, detached: `smoke-plan.sh run +pkg:harland +pkg:indium +pkg:authd`
   (35 min).
3. Push with lease, REAP to rz, send the final SHA to ritz-task-7255 and 7252.

For the REAP: c"" added 0, removed 0. Not done: sshd announces no sessions,
so no `svc --user` over ssh; authd does not announce live sessions again after
a svcd restart; `--user logs` is #7112's (told: svclog keeps its PATH form or
changes `collect`); console sudo is #7255's; no way to add a developer's key
(S-D6); no `svc remove`. ritz1 let a `Result<i64>` tail through where
`Result<()>` was declared; clang caught it. svcd.ritz is ~3500 lines: not
split, since #7112 and #7255 edit it. /ritz-review: ACCEPT. /ritz-sec: four
theories, all refuted, tests in test_sec_svc_user.ritz.
