# rythoz's package gate. The workspace's real entry point is `rz`; the room
# smoke plan runs `make -C projects/rythoz test` for an excluded package,
# which is why this target is phony (Make would otherwise take test/ as an
# already-up-to-date target and run nothing).
#
# An excluded package passes its compiler explicitly, as buddhafinger does.
# The skeleton builds and tests with ritz0 until it is ritz1-clean (epic
# #5182's port); the builder matrix treats it as non-gating for that reason.

COMPILER := ritz0
RZ := ../../rz

.PHONY: build test

build:
	$(RZ) build rythoz --compiler $(COMPILER)

test:
	$(RZ) test rythoz --compiler $(COMPILER)
	python3 -m pytest -q test/test_vendor_lib.py
