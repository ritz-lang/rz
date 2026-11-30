# rythoz's package gate. The workspace's real entry point is `rz`; the room
# smoke plan runs `make -C projects/rythoz test` for an excluded package,
# which is why this target is phony (Make would otherwise take test/ as an
# already-up-to-date target and run nothing).
.PHONY: build test

build:
	../../rz build rythoz

test:
	../../rz test rythoz
	python3 -m pytest -q test/test_vendor_lib.py
