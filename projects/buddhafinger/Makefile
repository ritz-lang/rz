# Buddhafinger's dedicated build and test entry point (AGAST #4813, epic
# #4782; docs/BUDDHAFINGER_PROPOSAL.md "Tests and build isolation").
#
# The editor builds and tests with ritz1 only, so every rz call
# here passes the compiler explicitly: rz's default is ritz0. rz.toml's
# [workspace.exclude] keeps the package out of `rz build --all` / `rz test
# --all`. This target is for local dev, where ritz1 comes from a
# host build (ritz1-bootstrap, below); CI's gate is main.yml's
# builder-matrix job (AGAST #4825, #4826), which runs the published builder
# image's own ritz1 in a container instead of calling this
# Makefile. projects/ritz/tools/test_buddhafinger_isolation.py and
# tools/test_builder_matrix.py pin all of that.

COMPILER := ritz1
RZ := ../../rz

.PHONY: suite all build test harland-test bench bench-check
all: build

# ritz1-bootstrap builds ritz1_bootstrap + ritz1; a no-op when both are
# current. ritz-lsp is built for test_lsp_editor.ritz's real-server smoke.
build:
	$(MAKE) -C ../ritz ritz1-bootstrap
	$(RZ) build ritz-lsp --compiler $(COMPILER)
	$(RZ) build buddhafinger --compiler $(COMPILER)

# The ritzunit suites, then the Harland acceptance test (AGAST #4833): the
# editor on Harland's serial console under QEMU, KVM where it works.
test: suite
	$(MAKE) harland-test

# The ritzunit suites alone: no QEMU. Nothing in the tools/ pytest runs this
# any more (AGAST #5098: it is a package build, not a unit test); the room
# smoke plan runs it for a buddhafinger change (`entry:buddhafinger`), and
# CI runs the same `rz test` in the builder-matrix job. main.yml's build-all
# job runs harland-test as its own step after installing QEMU, and ci-local
# runs that step on every train gate.
suite: build
	$(RZ) test buddhafinger --compiler $(COMPILER)

# tools/test_harland_console.sh boots the packaged Indium image (AGAST
# #4834): it builds the kernel, then indium's initramfs.pkgs through
# indium/tools/stage_initramfs.sh, whose buddhafinger entry builds the editor
# in the builder image with that image's $(COMPILER). It checks the staged
# editor's manifest names $(COMPILER).
harland-test:
	bash tools/test_harland_console.sh

# The benchmarks (AGAST #5276; bench/README.md) live in bench/*.ritz and run
# on ritzunit's harness (BN1, #5249): `./rz bench` builds each file with
# ritz1 and reports median/p95/min/MAD. bench-check compares each median
# with the checked-in bench/baseline.json. Kept out of `test`: timings are
# not functional results, though `rz test` smoke-runs every bench once.
#
# The threshold is a percentage: 100% fails only when a median is more than
# twice its baseline, which is the noise budget of a shared host. Re-record
# the baseline on the machine you gate on (bench/README.md), never loosen
# the threshold line by line.
BENCH_THRESHOLD := 100%

bench:
	$(MAKE) -C ../ritz ritz1-bootstrap
	$(RZ) bench buddhafinger

bench-check:
	$(MAKE) -C ../ritz ritz1-bootstrap
	$(RZ) bench buddhafinger --compare baseline --threshold $(BENCH_THRESHOLD)
