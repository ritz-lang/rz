# projects/ssh/Makefile - hermetic harness entry points (AGAST #5377)
#
# `test/` is also a directory, so every target here is .PHONY: a bare
# `test:` target would otherwise be "up to date" because the directory
# exists and would run nothing.

PYTHON ?= python3
HARNESS := test/harness/harness.py

.PHONY: harness-test harness-check record boot-test

# Record a fresh set in a scratch directory, validate it, then validate the
# checked-in set. Exit 77 means OpenSSH is absent; the script prints the
# reason, and it is reported as a skip, never as a pass.
harness-test:
	@$(PYTHON) -I $(HARNESS) selftest || { rc=$$?; \
		if [ $$rc -eq 77 ]; then \
			echo "harness-test: SKIPPED (see reason above)"; \
		else exit $$rc; fi; }

# Fixtures only; needs no OpenSSH.
harness-check:
	@$(PYTHON) -I $(HARNESS) selftest --offline

# Regenerate the checked-in transcripts. Never runs in CI.
record:
	@$(PYTHON) -I $(HARNESS) record

# The shipped Harland /bin/ssh against a hermetic sshd over TCP: init's run
# mode, then a prismterm. Needs QEMU and OVMF; exit 77 means OpenSSH is
# absent, reported as a skip. Not a `make test` target.
boot-test:
	@bash tools/test_ssh_boot.sh
