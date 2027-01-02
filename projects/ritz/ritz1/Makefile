# Makefile for ritz1 bootstrap compiler
#
# Compilation Model:
# ==================
# Each .ritz file compiles to one .ll file (1:1)
# Imports become external declarations (declare)
# Local definitions become full definitions (define)
# Final binary is linked from all object files
#
# Build flow:
#   ritz0 src/foo.ritz → build/foo.ll → build/foo.o
#   ld build/*.o → ritz1_bootstrap

# Compiler binaries.  BUILD_DIR is overridable so the fixed-point check and
# the seed cross-check build in their own directory.  RITZ1 is what compiles
# the `_sh` half; check_fixed_point.sh overrides it to make stage 3 the
# stage-2 compiler's work rather than stage 1's.
BUILD_DIR ?= build
RITZ0 = python3 ../ritz0/ritz0.py
RITZ1_BOOTSTRAP ?= $(BUILD_DIR)/ritz1_bootstrap
RITZ1_SELFHOSTED ?= $(BUILD_DIR)/ritz1
RITZ1 ?= $(RITZ1_BOOTSTRAP)

# === One build per build directory at a time ===
# Two makes in one BUILD_DIR race: both see a module stale, both write its
# .d.tmp and its .ll, and one's `mv` finds the file the other already moved.
# So every goal re-runs this Makefile under an exclusive flock on the build
# directory: a second build waits, then finds the tree up to date.  The make
# holding the lock names its directory in RITZ1_LOCKED_BUILD_DIR, so a make
# it starts on that same directory goes straight in rather than wait on
# itself; another BUILD_DIR (check_fixed_point.sh's) takes its own lock.  A
# dry run (-n, -q, -t) writes nothing, so it needs no lock.
RITZ1_BUILD_DIR_ABS := $(abspath $(BUILD_DIR))
RITZ1_MAKE_LETTERS := $(firstword -$(MAKEFLAGS))
RITZ1_DRY_RUN := $(foreach f,n q t,$(findstring $(f),$(RITZ1_MAKE_LETTERS)))
RITZ1_TAKE_LOCK := $(if $(strip $(RITZ1_DRY_RUN)),,$(filter-out $(RITZ1_LOCKED_BUILD_DIR),$(RITZ1_BUILD_DIR_ABS)))
ifneq ($(RITZ1_TAKE_LOCK),)
RITZ1_LOCK_GOALS := $(or $(MAKECMDGOALS),all)
.PHONY: $(RITZ1_LOCK_GOALS) ritz1-build-lock
$(RITZ1_LOCK_GOALS): ritz1-build-lock ; @:
ritz1-build-lock:
	@mkdir -p $(BUILD_DIR)
	@RITZ1_LOCKED_BUILD_DIR=$(RITZ1_BUILD_DIR_ABS) flock $(BUILD_DIR)/.lock \
	  $(MAKE) --no-print-directory $(RITZ1_LOCK_GOALS)
else

# Source files - each becomes a separate object file
SRC_DIR = src
SOURCES = \
	tokens_gen \
	lexer_scan_gen \
	lexer \
	ast \
	types \
	diag \
	out_of_memory \
	compile_arena \
	field_repeat \
	path_memo \
	name_index \
	newest_text \
	enum_names \
	impl_names \
	decl_notes \
	path_sets \
	ast_helpers \
	builtin_types \
	ast_expr_syntax \
	ast_type_syntax \
	const_fault \
	const_float \
	tuple_scope \
	ast_stmt_syntax \
	child_block \
	comparison_chain \
	ast_query \
	carrier_tags \
	match_place \
	unreachable_call \
	async_ast \
	async_try \
	async_trait \
	async_scan \
	async_interp \
	async_names \
	async_typing \
	async_await \
	async_tuple \
	async_analysis \
	async_slot \
	async_bind \
	async_moves \
	async_check \
	async_cycle \
	async_source \
	boxed_future \
	async_lower \
	import_vis \
	parser_gen \
	interp \
	interp_text \
	struct_index \
	struct_variants \
	monomorph \
	source_name \
	debug_shape \
	param_pass \
	mono_clone \
	impl_placement \
	impl_methods \
	generic_infer \
	ir_operand \
	emitter_core \
	emitter_debug \
	emitter_types \
	emitter_call_lower \
	emitter_decl \
	emitter_const_link \
	emitter_linkage \
	emitter_demand \
	instance_share \
	emitter_stmt_parts \
	emitter_abi \
	emitter_dest \
	emitter_ir \
	frame_limit \
	future_sizes \
	binder_check \
	body_names \
	private_fn \
	keep_one \
	fn_conflicts \
	const_owner \
	type_name_check \
	value_cycle \
	named_variants \
	narrowing \
	let_check \
	ref_check \
	written_type \
	array_member \
	deref_field \
	ownership \
	text_bridge \
	payload_type \
	emitter_seam \
	emitter_float \
	emitter_slice \
	emitter_aggregate \
	emitter_dispatch \
	emitter_expr_arith \
	emitter_expr_access \
	emitter_method_recv \
	emitter_expr_call \
	emitter_print \
	emitter_expr \
	emitter_try_check \
	expr_enum \
	emitter_match \
	emitter_try \
	enum_as_int \
	check_state \
	sema \
	sema_type \
	operand_float \
	operand_int \
	sema_probe \
	must_use \
	ctor_enum \
	no_effect \
	discarded_array \
	if_arm_value \
	arm_slot \
	sema_index_store \
	index_refuse \
	interp_check \
	pass_value \
	generic_method \
	field_slot \
	ref_loan \
	ref_value \
	own_type \
	view_type \
	init_parts \
	init_note \
	view_state \
	view_life \
	own_check \
	name_check \
	sema_walk \
	bool_check \
	array_len \
	bool_kind \
	payload_check \
	print_check \
	call_check \
	for_iterable \
	literal_slot \
	slot_kind \
	store_slot \
	float_slot \
	fn_slot \
	fn_ref_slot \
	slot_narrowing \
	struct_cast \
	float_compare \
	addr_deref \
	array_compare \
	struct_operand \
	operator_trait \
	operator_call \
	tail_value \
	trait_bound \
	wrapping \
	pointer_sum \
	ptr_arith \
	intrinsic_check \
	reachability \
	emitter_asm \
	emitter_stmt \
	emitter_consts \
	emitter \
	iface_text \
	fn_cache \
	import_paths \
	module_text \
	closure_scan \
	seen_names \
	decl_names \
	type_twins \
	main_abi \
	main

# ritzlib modules needed by ritz1
# - json/option/result pulled in for fn_cache.ritz (sig file I/O)
# - fmt_digits (ritzlib/fmt/digits.ritz): the integer digit routines
# - os_env (ritzlib/os/env.ritz) + span: main.ritz's RITZ_PATH lookup.
# - os_pid (ritzlib/os/pid.ritz): process_id, which names the scratch files
#   main, fn_cache and iface_text write before renaming into place.
# A nested module is named with `_` for `/`: see the
#   explicit ritzlib_os_env rules below, since the ritzlib_% pattern only
#   reaches top-level ritzlib/*.ritz.
# - timer (ritzlib/timer.ritz): RITZ1_PARSE_ONLY's clock.
# - fmt_display/impls/writer/spec: json.ritz's `impl Display for JsonError`
#   and the `{x}` formatting of main.ritz.
# - errno: io.ritz's vec_read_all_fd returns Err(errno).
# - path: fn_def_file_abs normalises a fn's defining file.
# - path_norm: path.ritz resolves through it.
# - sha256: the interface-text store key (iface_text.ritz).
# - cpu: sha256 asks it for the SHA instructions.
# - fs/fd: every path ritz1 opens, stats, makes or renames is a StrView;
#   fd_open and fs terminate it for the kernel.
# - sort: name_check and type_name_check report in source order.
# - ascii: the byte classes and digit values strview and fmt_digits use.
# - stdout_buffer: sys.ritz's buffer behind print.
# - utf8: json's writer keeps its output well-formed UTF-8.
RITZLIB_DIR = ../ritzlib
RITZLIB_MODULES = sys io str cstr fs fd ascii fmt_digits stdout_buffer string strview cmp hash siphash hashmap memory gvec drop option result json span os_env os_pid timer errno float bump fmt_display fmt_impls fmt_writer fmt_spec path path_norm cpu sha256 sort utf8

# Build artifacts
LL_FILES = $(patsubst %,$(BUILD_DIR)/%.ll,$(SOURCES))
OBJ_FILES = $(patsubst %,$(BUILD_DIR)/%.o,$(SOURCES))
RITZLIB_OBJ = $(patsubst %,$(BUILD_DIR)/ritzlib_%.o,$(RITZLIB_MODULES))

# Runtime - the one entry point: calls main(argc, argv, envp)
# and handles exit. ritz1's main(argc, argv) ignores envp; it reads RITZ_PATH
# through ritzlib.os.env.
#
# ritz1 links its own object of the tracked shim, not ../runtime's.
# That one is shared: build.py rewrites it whenever its producer
# stamp differs (rllvm), which is at the first hosted build of
# a fresh tree, mid-test-session.  Linked from there, ritz1 went stale under
# every test session and the next `make ritz1_bootstrap` relinked it while xdist
# workers were exec'ing it.  Built here it follows the .ll alone, so an
# edited shim still relinks ritz1_bootstrap and nothing else does.
RUNTIME_SRC = ../runtime/ritz_start.x86_64.ll

# Every .ll here (ritz0's, ritz1's and the shim) declares the hosted triple,
# build_pipeline.HOSTED_TRIPLE.  clang must be told it: with no
# --target it compiles for its own default (`x86_64-pc-linux-gnu` on Ubuntu)
# and warns -Woverride-module once per module.
CLANG_OBJ = clang --target=x86_64-unknown-linux-gnu
RUNTIME = $(BUILD_DIR)/ritz_start.x86_64.o

$(RUNTIME): $(RUNTIME_SRC) | $(BUILD_DIR)
	$(CLANG_OBJ) -c -o $@.tmp.$$$$ $< && mv -f $@.tmp.$$$$ $@ || { rm -f $@.tmp.$$$$; exit 1; }

# Link to a private temp file and rename it over the binary.
# ld unlinks its output and writes a new, not-yet-executable file in its
# place, so a test exec'ing ritz1 during a relink found it missing or got
# EACCES.  rename() within one directory is atomic: an exec sees the old
# binary or the new one, each whole, and a failed link leaves the old one.
# RITZ1_LD is the linker (tools/test_ritz1_incremental_deps.py substitutes
# one that fails, or that looks at the target before returning).
RITZ1_LD = ld
atomic_link = $(RITZ1_LD) $(LD_FLAGS) -o $@.tmp.$$$$ $(1) && mv -f $@.tmp.$$$$ $@ \
	|| { rm -f $@.tmp.$$$$; exit 1; }

# Compiler flags
LLC_FLAGS = -O2
LD_FLAGS = -dynamic-linker /lib64/ld-linux-x86-64.so.2 -lc

# Environment for import resolution
export RITZ_PATH = $(shell cd .. && pwd)

# === The seed ===
# SEED selects the compiler that builds stage 1:
#   ritz0       the historical Python bootstrap, and the recovery path when
#               a published seed is bad
#   <toolchain> a published toolchain's own ritz1; ../scripts/seed-compiler.sh
#               resolves the key to a binary without Python
#   auto        the most recently published toolchain on this host, else
#               ritz0 -- a checkout with nothing published must still build
#   <release>   a release name (`ritz1-v1`): the toolchain it froze, fetched
#               from its GitHub release and used only if its bytes hash to
#               the sha256 ../release/seeds pins
#               (docs/RELEASE.md)
# No SEED is the tree's default from ../release/seeds: `auto` on main, the
# seeding release on a release branch.
SEED_COMPILER_SH ?= ../scripts/seed-compiler.sh
RELEASE_SEED_SH = ../scripts/release-seed.sh
# A build seeded by a compiler no other checkout can resolve by key (a
# gate's base seed, ../scripts/base-seed.sh) keeps that compiler and its key
# in $(SEED_PIN_DIR) (`make pin-seed SEED=<key>`, which toolchain-build.sh
# runs).  A make given no SEED -- a gate job seeded with this build, rz
# rebuilding a copy of it -- compiles with the pinned seed: the build's
# objects came from it, and the two compilers' objects do not link
# together (ritz1 names a global `g__<hash>`, ritz0 `g`).  An explicit SEED
# drops the pin and rebuilds.
SEED_PIN_DIR = $(BUILD_DIR)/seed
SEED_PINNED :=
ifeq ($(strip $(SEED)),)
ifneq ($(wildcard $(SEED_PIN_DIR)/ritz1),)
SEED_PINNED := $(strip $(file < $(SEED_PIN_DIR)/key))
endif
endif
ifneq ($(SEED_PINNED),)
override SEED := $(SEED_PINNED)
SEED_MODE := seed
SEED_COMPILER := $(abspath $(SEED_PIN_DIR)/ritz1)
else
ifeq ($(strip $(SEED)),)
override SEED := $(shell $(RELEASE_SEED_SH) default 2>/dev/null)
endif
ifeq ($(strip $(SEED)),)
override SEED := auto
endif
SEED_RELEASE := $(shell $(RELEASE_SEED_SH) is-release '$(SEED)' 2>/dev/null && echo '$(SEED)')
SEED_ENV :=
ifneq ($(SEED_RELEASE),)
SEED_PIN := $(shell $(RELEASE_SEED_SH) pin $(SEED_RELEASE))
override SEED := $(word 1,$(SEED_PIN))
SEED_URL := $(or $(RZ_TOOLCHAIN_URL),$(shell $(RELEASE_SEED_SH) url $(SEED_RELEASE)))
SEED_ENV := RZ_TOOLCHAIN_PIN_SHA256=$(word 2,$(SEED_PIN)) RZ_TOOLCHAIN_URL='$(SEED_URL)'
endif
SEED_MODE := ritz0
SEED_COMPILER :=
ifeq ($(SEED),auto)
SEED_COMPILER := $(shell $(SEED_COMPILER_SH) --latest 2>/dev/null)
ifneq ($(strip $(SEED_COMPILER)),)
SEED_MODE := seed
endif
else ifneq ($(SEED),ritz0)
SEED_COMPILER := $(shell $(SEED_ENV) $(SEED_COMPILER_SH) $(SEED) 2>/dev/null)
ifeq ($(strip $(SEED_COMPILER)),)
$(error SEED=$(or $(SEED_RELEASE),$(SEED)): no published compiler for that toolchain key or release (see projects/ritz/docs/TOOLCHAIN.md and RELEASE.md; `SEED=ritz0` is the recovery path))
endif
SEED_MODE := seed
endif
endif

# A build is named by the seed that produced it.  Its mtime moves only when
# the mode or the seed key changes, so switching `SEED=ritz0` <=> a key
# rebuilds; an identical seed does not, and the incremental build stays
# incremental.  A ritz0 build is `ritz0` whichever word chose it: `SEED=ritz0`,
# or `auto` with nothing published.
SEED_STAMP = $(BUILD_DIR)/seed.stamp
$(SEED_STAMP): FORCE | $(BUILD_DIR)
	@printf '%s\n' '$(if $(filter seed,$(SEED_MODE)),seed $(SEED),ritz0)' > $@.tmp; \
	  cmp -s $@.tmp $@ 2>/dev/null || mv $@.tmp $@; \
	  rm -f $@.tmp
	@$(if $(SEED_PINNED),:,rm -rf $(SEED_PIN_DIR))

# Pin the seed this build was made with (see SEED_PIN_DIR), dated to the
# seed stamp so the objects it made stay current.
.PHONY: pin-seed
pin-seed: $(SEED_STAMP)
	@test '$(SEED_MODE)' = seed || { echo "pin-seed: SEED=$(SEED) is not a seed compiler" >&2; exit 1; }
	@mkdir -p $(SEED_PIN_DIR)
	@cp '$(SEED_COMPILER)' $(SEED_PIN_DIR)/ritz1.tmp && mv -f $(SEED_PIN_DIR)/ritz1.tmp $(SEED_PIN_DIR)/ritz1
	@printf '%s\n' '$(SEED)' > $(SEED_PIN_DIR)/key
	@touch -r $(SEED_STAMP) $(SEED_PIN_DIR)/ritz1 $(SEED_PIN_DIR)/key

# How a ritzlib module becomes its object.  ritz0 mode goes through the CAS
# store (a Python driver around ritz0); seed mode compiles it with the seed
# compiler and clang, so the seeded build's compile path has no Python at
# all.
ifeq ($(SEED_MODE),seed)
RITZLIB_DEPS = $(SEED_COMPILER) $(SEED_STAMP)
RITZLIB_COMPILE = $(SEED_COMPILER) $< -o $@.ll && $(CLANG_OBJ) -c -O2 $@.ll -o $@
RITZLIB_WHERE = seed compiler
else
RITZLIB_DEPS = $(RITZ0_STAMP) $(SEED_STAMP)
RITZLIB_COMPILE = $(CAS_OBJ) $< $@
RITZLIB_WHERE = artifact store
endif

.PHONY: all clean distclean ritz1_bootstrap bootstrap verify test stats

# Default target
all: ritz1_bootstrap

# Ensure build directory exists
$(BUILD_DIR):
	mkdir -p $(BUILD_DIR)

# === Pattern rules for module compilation ===

# === Import dependencies ===
# A module's IR bakes in the field offsets of every struct it reaches through
# its imports, so `foo.ll` must rebuild when any (transitively) imported .ritz
# changes -- not just foo.ritz.  Without this, changing a struct in
# emitter_core.ritz left every importer's .o with stale offsets and ritz1
# linked silently miscompiled.
#
# gcc -MMD style: each .ll recipe writes build/<name>.d listing its transitive
# imports (for both the ritz0 .ll and the self-hosted _sh.ll).  A missing .d
# means the .ll is missing too, so the first build is still correct.  The .d
# is written BEFORE compiling: a .ll that exists without its .d would never
# rebuild on an import change.
# -S skips site-packages: mkdeps needs only the standard library, and this
# runs once per module, so the interpreter's startup is paid hundreds of times.
MKDEPS = python3 -S mkdeps.py
-include $(wildcard $(BUILD_DIR)/*.d)

# Keep the .ll files.  They are intermediates of .ritz → .ll → .o, so make
# would delete them after a build; the next run then sees the .d naming a
# missing .ll and recompiles every module.
.SECONDARY: $(LL_FILES) $(patsubst %,$(BUILD_DIR)/%_sh.ll,$(SOURCES))

# ritz0's fingerprint (compiler_identity.hash_ritz0_sources, the one CAS keys
# and fn_cache use), rewritten only when it changes.  A ritz0 .ll
# depended on its .ritz alone, so after a ritz0 edit an incremental build kept
# the modules the old ritz0 compiled, and ritz1 kept the bug the edit fixed.
# RITZ0_ID prints the fingerprint; tools/test_ritz1_incremental_deps.py's fake
# ritz0 brings its own.
RITZ0_ID = cd ../ritz0 && python3 -c 'import compiler_identity as c; print(c.hash_ritz0_sources("."))'
RITZ0_STAMP = $(BUILD_DIR)/ritz0.hash
$(RITZ0_STAMP): FORCE | $(BUILD_DIR)
	@h=$$($(RITZ0_ID)) && \
	  if [ "$$(cat $@ 2>/dev/null)" != "$$h" ]; then echo "$$h" > $@; fi

.PHONY: FORCE
FORCE:

# Compile .ritz to .ll (1:1, with imports as external declarations).
# All modules use --no-runtime: main.ritz defines main(), and _start comes
# from runtime/ritz_start*.o at link time.
# A compiler whose own cache holds the module leaves the .ll as it is, its
# time too, so each recipe touches it: older than its source, it would be
# compiled again by every make.
ifeq ($(SEED_MODE),seed)
# A published compiler builds stage 1.  It is the self-hosted `ritz1` of the
# seed, so it emits the `_sh`-style IR the old `ritz0` path emitted: no
# `--no-runtime`, because the seed has no Python runtime to ask about.
$(BUILD_DIR)/%.ll: $(SRC_DIR)/%.ritz $(SEED_COMPILER) $(SEED_STAMP) | $(BUILD_DIR)
	@echo "Seeded compiling $< → $@ (seed $(SEED))"
	@$(MKDEPS) $< $@ $(BUILD_DIR)/$*_sh.ll > $(BUILD_DIR)/$*.d.tmp && mv $(BUILD_DIR)/$*.d.tmp $(BUILD_DIR)/$*.d
	$(SEED_COMPILER) $< -o $@
	@touch $@
else
$(BUILD_DIR)/%.ll: $(SRC_DIR)/%.ritz $(RITZLIB_DEPS) | $(BUILD_DIR)
	@echo "Compiling $< → $@"
	@$(MKDEPS) $< $@ $(BUILD_DIR)/$*_sh.ll > $(BUILD_DIR)/$*.d.tmp && mv $(BUILD_DIR)/$*.d.tmp $(BUILD_DIR)/$*.d
	$(RITZ0) $< --no-runtime -o $@
	@touch $@
endif

# Compile .ll to .o (use clang directly for LLVM IR)
$(BUILD_DIR)/%.o: $(BUILD_DIR)/%.ll
	@echo "Compiling $< → $@"
	$(CLANG_OBJ) -c -O2 $< -o $@

# === ritzlib modules: from the shared artifact store ===
# `cas.py get-or-build` returns the ritz0 --no-runtime object of a module
# from ~/.cache/ritz/cas ($RITZ_CACHE_DIR), compiling and storing it on a miss,
# with build.py's key and object flags.  So the ritz1 build, build.py,
# test_runner and the regression matrix share one compiled copy of each
# ritzlib module, across every worktree on the machine.  A per-worktree
# ritz0 + `clang -c -O2` pair would use a key nothing else could hit.
# The .d still lists the transitive imports, so an edit re-runs the shim
# (whose key covers the closure anyway).  $(RITZ0_STAMP) is a prerequisite
# too: the key already covers ritz0's codegen, but with no
# dependency on the stamp an incremental build never asked the store again
# and linked ritzlib objects the pre-edit ritz0 had compiled.
CAS_OBJ = python3 ../cas.py get-or-build

$(BUILD_DIR)/ritzlib_%.o: $(RITZLIB_DIR)/%.ritz $(RITZLIB_DEPS) | $(BUILD_DIR)
	@echo "ritzlib/$*.ritz → $@ ($(RITZLIB_WHERE))"
	@$(MKDEPS) $< $@ > $(BUILD_DIR)/ritzlib_$*.d.tmp && mv $(BUILD_DIR)/ritzlib_$*.d.tmp $(BUILD_DIR)/ritzlib_$*.d
	$(RITZLIB_COMPILE)

# Nested ritzlib modules (ritzlib/os/env.ritz -> ritzlib_os_env).  Explicit
# rules beat the ritzlib_% pattern above, which would look for os_env.ritz.
$(BUILD_DIR)/ritzlib_os_env.o: $(RITZLIB_DIR)/os/env.ritz $(RITZLIB_DEPS) | $(BUILD_DIR)
	@echo "ritzlib/os/env.ritz → $@ ($(RITZLIB_WHERE))"
	@$(MKDEPS) $< $@ > $(BUILD_DIR)/ritzlib_os_env.d.tmp && mv $(BUILD_DIR)/ritzlib_os_env.d.tmp $(BUILD_DIR)/ritzlib_os_env.d
	$(RITZLIB_COMPILE)

$(BUILD_DIR)/ritzlib_os_pid.o: $(RITZLIB_DIR)/os/pid.ritz $(RITZLIB_DEPS) | $(BUILD_DIR)
	@echo "ritzlib/os/pid.ritz → $@ ($(RITZLIB_WHERE))"
	@$(MKDEPS) $< $@ > $(BUILD_DIR)/ritzlib_os_pid.d.tmp && mv $(BUILD_DIR)/ritzlib_os_pid.d.tmp $(BUILD_DIR)/ritzlib_os_pid.d
	$(RITZLIB_COMPILE)

$(BUILD_DIR)/ritzlib_fmt_digits.o: $(RITZLIB_DIR)/fmt/digits.ritz $(RITZLIB_DEPS) | $(BUILD_DIR)
	@echo "ritzlib/fmt/digits.ritz → $@ ($(RITZLIB_WHERE))"
	@$(MKDEPS) $< $@ > $(BUILD_DIR)/ritzlib_fmt_digits.d.tmp && mv $(BUILD_DIR)/ritzlib_fmt_digits.d.tmp $(BUILD_DIR)/ritzlib_fmt_digits.d
	$(RITZLIB_COMPILE)

$(BUILD_DIR)/ritzlib_fmt_display.o: $(RITZLIB_DIR)/fmt/display.ritz $(RITZLIB_DEPS) | $(BUILD_DIR)
	@echo "ritzlib/fmt/display.ritz → $@ ($(RITZLIB_WHERE))"
	@$(MKDEPS) $< $@ > $(BUILD_DIR)/ritzlib_fmt_display.d.tmp && mv $(BUILD_DIR)/ritzlib_fmt_display.d.tmp $(BUILD_DIR)/ritzlib_fmt_display.d
	$(RITZLIB_COMPILE)

$(BUILD_DIR)/ritzlib_fmt_impls.o: $(RITZLIB_DIR)/fmt/impls.ritz $(RITZLIB_DEPS) | $(BUILD_DIR)
	@echo "ritzlib/fmt/impls.ritz → $@ ($(RITZLIB_WHERE))"
	@$(MKDEPS) $< $@ > $(BUILD_DIR)/ritzlib_fmt_impls.d.tmp && mv $(BUILD_DIR)/ritzlib_fmt_impls.d.tmp $(BUILD_DIR)/ritzlib_fmt_impls.d
	$(RITZLIB_COMPILE)

$(BUILD_DIR)/ritzlib_fmt_writer.o: $(RITZLIB_DIR)/fmt/writer.ritz $(RITZLIB_DEPS) | $(BUILD_DIR)
	@echo "ritzlib/fmt/writer.ritz → $@ ($(RITZLIB_WHERE))"
	@$(MKDEPS) $< $@ > $(BUILD_DIR)/ritzlib_fmt_writer.d.tmp && mv $(BUILD_DIR)/ritzlib_fmt_writer.d.tmp $(BUILD_DIR)/ritzlib_fmt_writer.d
	$(RITZLIB_COMPILE)

$(BUILD_DIR)/ritzlib_fmt_spec.o: $(RITZLIB_DIR)/fmt/spec.ritz $(RITZLIB_DEPS) | $(BUILD_DIR)
	@echo "ritzlib/fmt/spec.ritz → $@ ($(RITZLIB_WHERE))"
	@$(MKDEPS) $< $@ > $(BUILD_DIR)/ritzlib_fmt_spec.d.tmp && mv $(BUILD_DIR)/ritzlib_fmt_spec.d.tmp $(BUILD_DIR)/ritzlib_fmt_spec.d
	$(RITZLIB_COMPILE)

# === Build ritz1_bootstrap from source using ritz0 ===
ritz1_bootstrap: $(RITZ1_BOOTSTRAP)

$(RITZ1_BOOTSTRAP): $(OBJ_FILES) $(RITZLIB_OBJ) $(RUNTIME)
	@echo "=== Linking ritz1_bootstrap ==="
	$(call atomic_link,$(RUNTIME) $(OBJ_FILES) $(RITZLIB_OBJ))
	@echo "✓ ritz1_bootstrap binary created: $(RITZ1_BOOTSTRAP)"
	@ls -lh $@

# === Bootstrap: Use ritz1 to compile itself ===
bootstrap: $(RITZ1_SELFHOSTED)
	@echo "✓ Bootstrap complete: $(RITZ1_SELFHOSTED)"
	@ls -lh $(RITZ1_SELFHOSTED)
ifeq ($(SEED_MODE),seed)
ifeq ($(BUILD_DIR),build)
# Stage 1 came from a published seed, so the fixed-point claim that matters
# is that the next compiler rebuilds itself: stage 2 compiles the sources
# again and must emit stage 3 byte for byte.
	@bash ../../builder/check_fixed_point.sh .
endif
endif

# Self-hosted compilation uses the same pattern
# Each module is compiled by ritz1 instead of ritz0.  RITZ1 is stage 1 by
# default; check_fixed_point.sh overrides it with stage 2.
SELFHOSTED_LL = $(patsubst %,$(BUILD_DIR)/%_sh.ll,$(SOURCES))
SELFHOSTED_OBJ = $(patsubst %,$(BUILD_DIR)/%_sh.o,$(SOURCES))

$(BUILD_DIR)/%_sh.ll: $(SRC_DIR)/%.ritz $(RITZ1) | $(BUILD_DIR)
	@echo "Self-compiling $< → $@"
	$(RITZ1) $< -o $@
	@touch $@

$(BUILD_DIR)/%_sh.o: $(BUILD_DIR)/%_sh.ll
	@echo "Compiling $< → $@"
	$(CLANG_OBJ) -c -O2 $< -o $@

# ritzlib for the self-hosted link, compiled by the same compiler that
# compiles the `_sh` half.  A method's symbol carries its type declaration's
# key; a published seed may predate the key, so the seed-built
# RITZLIB_OBJ has unkeyed definitions while stage 1 emits keyed calls.  Both
# sides of the self-hosted link must come from one compiler.
SELFHOSTED_RITZLIB_OBJ = $(patsubst %,$(BUILD_DIR)/ritzlib_%_sh.o,$(RITZLIB_MODULES))

$(BUILD_DIR)/ritzlib_%_sh.o: $(RITZLIB_DIR)/%.ritz $(RITZ1) | $(BUILD_DIR)
	@echo "Self-compiling ritzlib/$*.ritz → $@"
	@$(MKDEPS) $< $@ > $(BUILD_DIR)/ritzlib_$*_sh.d.tmp && mv $(BUILD_DIR)/ritzlib_$*_sh.d.tmp $(BUILD_DIR)/ritzlib_$*_sh.d
	$(RITZ1) $< -o $(BUILD_DIR)/ritzlib_$*_sh.ll
	$(CLANG_OBJ) -c -O2 $(BUILD_DIR)/ritzlib_$*_sh.ll -o $@

# Nested ritzlib modules: the pattern above only reaches top-level
# ritzlib/*.ritz, as it does for RITZLIB_OBJ.
$(BUILD_DIR)/ritzlib_os_env_sh.o: $(RITZLIB_DIR)/os/env.ritz $(RITZ1) | $(BUILD_DIR)
	@echo "Self-compiling ritzlib/os/env.ritz → $@"
	@$(MKDEPS) $< $@ > $(BUILD_DIR)/ritzlib_os_env_sh.d.tmp && mv $(BUILD_DIR)/ritzlib_os_env_sh.d.tmp $(BUILD_DIR)/ritzlib_os_env_sh.d
	$(RITZ1) $< -o $(BUILD_DIR)/ritzlib_os_env_sh.ll
	$(CLANG_OBJ) -c -O2 $(BUILD_DIR)/ritzlib_os_env_sh.ll -o $@

$(BUILD_DIR)/ritzlib_os_pid_sh.o: $(RITZLIB_DIR)/os/pid.ritz $(RITZ1) | $(BUILD_DIR)
	@echo "Self-compiling ritzlib/os/pid.ritz → $@"
	@$(MKDEPS) $< $@ > $(BUILD_DIR)/ritzlib_os_pid_sh.d.tmp && mv $(BUILD_DIR)/ritzlib_os_pid_sh.d.tmp $(BUILD_DIR)/ritzlib_os_pid_sh.d
	$(RITZ1) $< -o $(BUILD_DIR)/ritzlib_os_pid_sh.ll
	$(CLANG_OBJ) -c -O2 $(BUILD_DIR)/ritzlib_os_pid_sh.ll -o $@

$(BUILD_DIR)/ritzlib_fmt_digits_sh.o: $(RITZLIB_DIR)/fmt/digits.ritz $(RITZ1) | $(BUILD_DIR)
	@echo "Self-compiling ritzlib/fmt/digits.ritz → $@"
	@$(MKDEPS) $< $@ > $(BUILD_DIR)/ritzlib_fmt_digits_sh.d.tmp && mv $(BUILD_DIR)/ritzlib_fmt_digits_sh.d.tmp $(BUILD_DIR)/ritzlib_fmt_digits_sh.d
	$(RITZ1) $< -o $(BUILD_DIR)/ritzlib_fmt_digits_sh.ll
	$(CLANG_OBJ) -c -O2 $(BUILD_DIR)/ritzlib_fmt_digits_sh.ll -o $@

$(BUILD_DIR)/ritzlib_fmt_display_sh.o: $(RITZLIB_DIR)/fmt/display.ritz $(RITZ1) | $(BUILD_DIR)
	@echo "Self-compiling ritzlib/fmt/display.ritz → $@"
	@$(MKDEPS) $< $@ > $(BUILD_DIR)/ritzlib_fmt_display_sh.d.tmp && mv $(BUILD_DIR)/ritzlib_fmt_display_sh.d.tmp $(BUILD_DIR)/ritzlib_fmt_display_sh.d
	$(RITZ1) $< -o $(BUILD_DIR)/ritzlib_fmt_display_sh.ll
	$(CLANG_OBJ) -c -O2 $(BUILD_DIR)/ritzlib_fmt_display_sh.ll -o $@

$(BUILD_DIR)/ritzlib_fmt_impls_sh.o: $(RITZLIB_DIR)/fmt/impls.ritz $(RITZ1) | $(BUILD_DIR)
	@echo "Self-compiling ritzlib/fmt/impls.ritz → $@"
	@$(MKDEPS) $< $@ > $(BUILD_DIR)/ritzlib_fmt_impls_sh.d.tmp && mv $(BUILD_DIR)/ritzlib_fmt_impls_sh.d.tmp $(BUILD_DIR)/ritzlib_fmt_impls_sh.d
	$(RITZ1) $< -o $(BUILD_DIR)/ritzlib_fmt_impls_sh.ll
	$(CLANG_OBJ) -c -O2 $(BUILD_DIR)/ritzlib_fmt_impls_sh.ll -o $@

$(BUILD_DIR)/ritzlib_fmt_writer_sh.o: $(RITZLIB_DIR)/fmt/writer.ritz $(RITZ1) | $(BUILD_DIR)
	@echo "Self-compiling ritzlib/fmt/writer.ritz → $@"
	@$(MKDEPS) $< $@ > $(BUILD_DIR)/ritzlib_fmt_writer_sh.d.tmp && mv $(BUILD_DIR)/ritzlib_fmt_writer_sh.d.tmp $(BUILD_DIR)/ritzlib_fmt_writer_sh.d
	$(RITZ1) $< -o $(BUILD_DIR)/ritzlib_fmt_writer_sh.ll
	$(CLANG_OBJ) -c -O2 $(BUILD_DIR)/ritzlib_fmt_writer_sh.ll -o $@

$(BUILD_DIR)/ritzlib_fmt_spec_sh.o: $(RITZLIB_DIR)/fmt/spec.ritz $(RITZ1) | $(BUILD_DIR)
	@echo "Self-compiling ritzlib/fmt/spec.ritz → $@"
	@$(MKDEPS) $< $@ > $(BUILD_DIR)/ritzlib_fmt_spec_sh.d.tmp && mv $(BUILD_DIR)/ritzlib_fmt_spec_sh.d.tmp $(BUILD_DIR)/ritzlib_fmt_spec_sh.d
	$(RITZ1) $< -o $(BUILD_DIR)/ritzlib_fmt_spec_sh.ll
	$(CLANG_OBJ) -c -O2 $(BUILD_DIR)/ritzlib_fmt_spec_sh.ll -o $@

$(RITZ1_SELFHOSTED): $(SELFHOSTED_OBJ) $(SELFHOSTED_RITZLIB_OBJ) $(RUNTIME)
	@echo "=== Linking self-hosted ritz1 ==="
	# Link ritzlib_*_sh.o FIRST so its strong symbols (T) win over the
	# ritz1-compiled weak_odr (W) duplicates in $(SELFHOSTED_OBJ).
	# Without this, buggy ritz1-emitted malloc/realloc/etc. are used.
	$(call atomic_link,$(RUNTIME) $(SELFHOSTED_RITZLIB_OBJ) $(SELFHOSTED_OBJ))
	@echo "✓ Self-hosted binary created: $(RITZ1_SELFHOSTED)"
	@ls -lh $@

# === Verify bootstrap ===
verify: $(RITZ1_BOOTSTRAP) $(RITZ1_SELFHOSTED)
	@echo "=== Verification ==="
	@ls -lh $(RITZ1_BOOTSTRAP) $(RITZ1_SELFHOSTED)
	@echo "Testing ritz1_bootstrap..."
	@echo "fn main() -> i32" > $(BUILD_DIR)/test_verify.ritz
	@echo "  42" >> $(BUILD_DIR)/test_verify.ritz
	$(RITZ1_BOOTSTRAP) $(BUILD_DIR)/test_verify.ritz -o $(BUILD_DIR)/test_verify.ll
	@echo "Testing ritz1..."
	$(RITZ1_SELFHOSTED) $(BUILD_DIR)/test_verify.ritz -o $(BUILD_DIR)/test_verify_sh.ll
	@echo "✓ Both compilers work"

# === Test ===
test: $(RITZ1_BOOTSTRAP)
	@echo "=== Testing ritz1_bootstrap ==="
	@echo "fn main() -> i32" > $(BUILD_DIR)/test_bootstrap.ritz
	@echo "  42" >> $(BUILD_DIR)/test_bootstrap.ritz
	$(RITZ1_BOOTSTRAP) $(BUILD_DIR)/test_bootstrap.ritz -o $(BUILD_DIR)/test_bootstrap.ll
	@echo "✓ Test passed"

# === Statistics ===
stats:
	@echo "=== Build Statistics ==="
	@echo "Source files: $(words $(SOURCES))"
	@for src in $(SOURCES); do \
		wc -l $(SRC_DIR)/$$src.ritz 2>/dev/null || true; \
	done
	@echo ""
	@echo "Binaries:"
	@ls -lh $(RITZ1_BOOTSTRAP) $(RITZ1_SELFHOSTED) 2>/dev/null || echo "  (not yet built)"

# === Clean ===
clean:
	@echo "Cleaning build artifacts..."
	rm -f $(BUILD_DIR)/*.ll $(BUILD_DIR)/*.s $(BUILD_DIR)/*.o $(BUILD_DIR)/*.d
	@echo "✓ Build artifacts cleaned"

distclean: clean
	@echo "Removing binaries..."
	rm -f $(RITZ1_BOOTSTRAP) $(RITZ1_SELFHOSTED)
	@echo "✓ All artifacts removed"
endif
