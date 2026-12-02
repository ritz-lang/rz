# deckard's package gate. The workspace's real entry point is `rz`; the room
# smoke plan runs `make -C projects/deckard test` for an excluded package,
# which is why this target is phony (Make would otherwise take test/ as an
# already-up-to-date target and run nothing).
#
# deckard passes the compiler explicitly, as rythoz and z8 do: the host's
# self-hosted ritz1 cannot yet emit its object and string layers, while the
# builder image's compiler can. ritz0 builds and tests it here; the builder
# matrix treats ritz1 as non-gating until that is fixed (epic #5194).
COMPILER := ritz0

.PHONY: build test

build:
	../../rz build deckard --compiler $(COMPILER)

test:
	../../rz test deckard --compiler $(COMPILER)
