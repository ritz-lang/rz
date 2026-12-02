# z8's package gate. The workspace's real entry point is `rz`; the room
# smoke plan runs `make -C projects/z8 test` for an excluded package, which
# is why this target is phony (Make would otherwise take test/ as an
# already-up-to-date target and run nothing).
#
# z8 passes the compiler explicitly: its object and string layers use shapes
# and moves the host's self-hosted ritz1 cannot yet emit, while the builder
# image's compiler (the CI gate) can. ritz0 builds and tests it here, as
# buddhafinger's Makefile passes ritz1 for the same reason.
COMPILER := ritz0
RZ := ../../rz

.PHONY: build test

build:
	$(RZ) build z8 --compiler $(COMPILER)

test:
	$(RZ) test z8 --compiler $(COMPILER)
