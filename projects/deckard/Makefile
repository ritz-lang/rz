# deckard's package gate. The workspace's real entry point is `rz`; the room
# smoke plan runs `make -C projects/deckard test` for an excluded package,
# which is why this target is phony (Make would otherwise take test/ as an
# already-up-to-date target and run nothing).
.PHONY: build test

build:
	../../rz build deckard

test:
	../../rz test deckard
