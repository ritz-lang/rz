# The Ritz builder image (AGAST #4822, epic #4783): ritz1, rz and
# the Ritz sources a package imports, on the smallest base that runs them.
#
# Build it with projects/builder/test.sh, which does the two passes below
# from a clean `git archive` of one commit and then tests the image.  The
# context is the repository root:
#
#   docker build -f projects/builder/Dockerfile --target bootstrap -t rz-builder-bootstrap .
#   docker build -f projects/builder/Dockerfile --build-arg RZ_COMMIT=<sha> \
#       --build-arg RITZ1_SHA256=<sha256 of the bootstrap's ritz1> -t rz-builder .
#
# The second pass needs the first's ritz1 sha256 for the image's
# label; the runtime stage checks it against the binary it ships, so a label
# that does not match the binary fails the build.  BuildKit reuses the
# bootstrap stage's layers, so the second pass costs only the runtime stage.
#
# AGAST #5073: `--build-arg SEED=<toolchain key>` builds the compiler with a
# published compiler instead of ritz0 (whose tree, CAS and llvmlite are then
# not installed at all).  The seed is fetched by
# projects/ritz/scripts/seed-compiler.sh from RZ_TOOLCHAIN_URL (or a cache the
# builder covers) and the bootstrap writes the next compiler from it; the
# stage 2 == stage 3 check still runs.  `SEED=auto` (the default) uses the
# most recently published seed it can resolve, else ritz0.
#
# Stages:
#   toolchain  Debian + clang/lld/llvm 21 (CI's CLANG_VERSION) + binutils,
#              make and Python: everything that builds the compiler.
#   bootstrap  seed -> ritz1_bootstrap -> ritz1, the stage 2 == stage 3
#              check, then the runtime tree (ritzlib and ritzunit packed)
#              and the native tools staged.
#   runtime    the base image + Python's standard library + the Vulkan
#              loader + those two. The default target, and the image.
#
# projects/builder/README.md has the survey behind every choice here.

# Debian 13 slim, pinned by digest: glibc, because ritz1 and every
# hosted Ritz binary name /lib64/ld-linux-x86-64.so.2 as their interpreter
# and ritz1 has DT_NEEDED libc.so.6 (README, "Base image").
ARG BASE=debian:trixie-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0
ARG LLVM_MAJOR=21
# The bootstrap's seed (AGAST #5073): `ritz0`, a published toolchain key, or
# `auto`.  Global so the bootstrap stage can declare the same default.
ARG SEED=auto
ARG RZ_TOOLCHAIN_URL=

FROM ${BASE} AS toolchain
ARG LLVM_MAJOR
ARG DEBIAN_FRONTEND=noninteractive
# apt.llvm.org's signing key, pinned by checksum.
ADD --checksum=sha256:8b2a587ffd672c4687e7581dad4b2f6c1bb2ad6b480cd9771ba2ff48e0b8c75d \
    https://apt.llvm.org/llvm-snapshot.gpg.key /etc/apt/trusted.gpg.d/apt.llvm.org.asc
RUN set -eu; \
    chmod 644 /etc/apt/trusted.gpg.d/apt.llvm.org.asc; \
    apt-get update; \
    apt-get install -y --no-install-recommends ca-certificates; \
    echo "deb https://apt.llvm.org/trixie/ llvm-toolchain-trixie-${LLVM_MAJOR} main" \
        > /etc/apt/sources.list.d/llvm.list; \
    apt-get update; \
    apt-get install -y --no-install-recommends \
        "clang-${LLVM_MAJOR}" "lld-${LLVM_MAJOR}" "llvm-${LLVM_MAJOR}" \
        binutils make python3 python3-venv curl; \
    rm -rf /var/lib/apt/lists/*
# The pin CI applies (.github/actions/setup): the versioned bindir first on
# PATH, so bare `clang`, `ld.lld`, `lld-link` and `llvm-ar` are LLVM 21.
ENV PATH=/usr/lib/llvm-${LLVM_MAJOR}/bin:$PATH

# git, for the packages whose tests run it beside their own code (deckard).
# Built from a pinned release rather than Debian's: the tests compare
# deckard's output with git's, and trixie's 2.47 writes different messages
# and templates than the git CI's test-all runs. No perl, python or gettext;
# collect_git.sh takes the binaries and libraries the tests need.
FROM ${BASE} AS git
ARG DEBIAN_FRONTEND=noninteractive
ARG GIT_VERSION=2.53.0
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
        gcc make libc6-dev libcurl4-openssl-dev zlib1g-dev xz-utils \
 && rm -rf /var/lib/apt/lists/*
ADD --checksum=sha256:5818bd7d80b061bbbdfec8a433d609dc8818a05991f731ffc4a561e2ca18c653 \
    https://www.kernel.org/pub/software/scm/git/git-${GIT_VERSION}.tar.xz /tmp/git.tar.xz
COPY projects/builder/collect_toolchain.sh projects/builder/collect_git.sh /tmp/collect/
RUN mkdir /tmp/git \
 && tar -C /tmp/git --strip-components=1 -xf /tmp/git.tar.xz \
 && make -C /tmp/git -j"$(nproc)" prefix=/usr \
        NO_PERL=1 NO_PYTHON=1 NO_TCLTK=1 NO_GETTEXT=1 NO_EXPAT=1 \
        INSTALL_SYMLINKS=1 SKIP_DASHED_BUILT_INS=1 strip install >/dev/null \
 && bash /tmp/collect/collect_git.sh /gittool

FROM toolchain AS bootstrap
ARG LLVM_MAJOR
ARG SEED=auto
ARG RZ_TOOLCHAIN_URL=
ENV RZ_TOOLCHAIN_URL=${RZ_TOOLCHAIN_URL}
# ritz0, the first stage of the historical bootstrap, is Python on llvmlite;
# the lock is the version CI installs.  Only the bootstrap needs it, and only
# when ritz0 is the seed: a published seed is a compiled ritz1, so nothing
# Python compiles the next compiler (AGAST #5073).
COPY projects/ritz/requirements.lock /tmp/requirements.lock
RUN if printf '%s' "$SEED" | grep -Eq '^[0-9a-f]{1,64}$'; then \
        echo "SEED=$SEED: seeded by a published compiler, not ritz0"; \
    else \
        python3 -m venv /opt/venv \
        && /opt/venv/bin/pip install --no-cache-dir -c /tmp/requirements.lock llvmlite; \
    fi
# pytest, CI's pinned one, for the packages whose test.sh runs it (rllvm,
# razm: AGAST #4847). Pure Python, so it is installed apart and copied into
# the runtime's dist-packages; the image has no pip and no venv.
RUN /opt/venv/bin/pip install --no-cache-dir --no-compile --target /pytest \
        -c /tmp/requirements.lock pytest \
 && rm -rf /pytest/bin
ENV PATH=/opt/venv/bin:$PATH \
    RITZ_CACHE_DIR=/tmp/ritz-cas
COPY . /src
WORKDIR /src
# Empty by default. projects/ritz/scripts/ritz1-jobs.sh then caps the
# bootstrap at min(nproc, 8). Pass --build-arg RITZ1_JOBS=12 on a machine
# that can take it. An empty value is the cap, not -j0. Declared here so a
# different width does not redo the toolchain install above.
ARG RITZ1_JOBS=
ENV RITZ1_JOBS=${RITZ1_JOBS}
# The seed compiles stage 1, stage 1 compiles stage 2.  A seeded build ran
# the stage 2 == stage 3 check itself (ritz1/Makefile's bootstrap target);
# the ritz0 path still runs it here.
RUN make -C projects/ritz ritz1-bootstrap SEED="${SEED}"
RUN if printf '%s' "$SEED" | grep -Eq '^[0-9a-f]{1,64}$'; then \
        echo "seeded: stage 2 == stage 3 was checked by the bootstrap"; \
    else \
        bash projects/builder/check_fixed_point.sh projects/ritz/ritz1; \
    fi
# ritzlib and ritzunit are packed in place, by this image's ritz1
# and driver, so every container links their archives instead of compiling
# both on its cold CAS; rllvm and razm are built once, for the image
# (pack_tree.py, AGAST #4867). The system python3, which has no llvmlite:
# then ritz1 builds rllvm and razm, as it did in a container.
RUN python3 projects/builder/stage_tree.py /src /stage \
 && /usr/bin/python3 projects/builder/pack_tree.py /stage --compiler ritz1 \
 && bash projects/builder/collect_toolchain.sh /toolchain \
        clang ld.lld lld-link llvm-ar as ld readelf objcopy ar nm objdump \
 && { echo "ritz1 $(sha256sum < /stage/projects/ritz/ritz1/build/ritz1 | cut -d' ' -f1)"; \
      echo "clang $(clang --version | head -1)"; \
      echo "binutils $(ld --version | head -1)"; } > /stage/BUILDER_INFO \
 && cat /stage/BUILDER_INFO

FROM ${BASE} AS runtime
ARG LLVM_MAJOR
ARG RZ_COMMIT
ARG RITZ1_SHA256
ARG DEBIAN_FRONTEND=noninteractive
# python3-minimal alone lacks tomllib, shutil, tempfile and concurrent.futures,
# which rz imports; libpython3.13-stdlib is the rest of the standard library.
# libvulkan1: test.sh's `rz build --all` links vulkan-samples with -lvulkan, and the
# base image has no loader. The link resolves `libvulkan.so`, which only the
# 37 MB -dev package ships; the runtime's `.so.1` plus this symlink is 0.6 MB.
# openssl and ca-certificates: deckard's https test mints a throwaway CA and
# leaf with the CLI, and refuses that CA against the system trust store,
# which must exist to be checked against. libssl and libcrypto are the ones
# Python already loads.
RUN apt-get update \
 && apt-get install -y --no-install-recommends python3-minimal libpython3.13-stdlib libvulkan1 openssl ca-certificates \
 && ln -s libvulkan.so.1 /usr/lib/x86_64-linux-gnu/libvulkan.so \
 && rm -rf /var/lib/apt/lists/* /var/cache/apt/* /var/log/apt /var/log/dpkg.log
COPY --from=bootstrap /toolchain/ /
COPY --from=git /gittool/ /
COPY --from=bootstrap /stage/ /rz/
COPY --from=bootstrap /pytest/ /usr/lib/python3/dist-packages/
# The single-package entrypoint (AGAST #4823). It is not part of /rz: a
# package build runs ./rz0 from a private workspace copied out of /rz.
COPY projects/builder/entrypoint.sh /usr/local/bin/rz-builder
COPY projects/builder/summary.py /usr/local/lib/rz-builder/summary.py
RUN chmod 755 /usr/local/bin/rz-builder
ENTRYPOINT ["/usr/local/bin/rz-builder"]
# The labels must name what ships: refuse a missing commit, and a ritz1 sha256
# that is not this binary's.
RUN set -eu; \
    test -n "${RZ_COMMIT}" || { echo "RZ_COMMIT build-arg is required" >&2; exit 1; }; \
    echo "${RITZ1_SHA256}  /rz/projects/ritz/ritz1/build/ritz1" | sha256sum -c -; \
    echo "rz ${RZ_COMMIT}" >> /rz/BUILDER_INFO
# RITZ_PACKAGES: ritzunit's packed ritz.toml names ritzlib by version, and
# /rz/packages/<name>/<version> links to the packed tree. RITZ_RLLVM, RITZ_RLD and
# RITZ_RAZM: the producers the archives were packed with (pack_tree.py); the
# entrypoint drops all three for a mounted checkout (RZ_ROOT), which builds its own.
ENV PATH=/usr/lib/llvm-${LLVM_MAJOR}/bin:$PATH \
    RITZ_CACHE_DIR=/tmp/ritz-cas \
    RITZ_PACKAGES=/rz/packages \
    RITZ_RLLVM=/rz/producers/rllvm \
    RITZ_RAZM=/rz/producers/razm \
    RITZ_RLD=/rz/producers/rld
WORKDIR /rz
LABEL org.opencontainers.image.title="rz-builder" \
      org.opencontainers.image.description="ritz1, rz and the Ritz sources a package imports" \
      org.opencontainers.image.source="https://github.com/ritz-lang/rz" \
      org.opencontainers.image.revision="${RZ_COMMIT}" \
      dev.ritz.rz.commit="${RZ_COMMIT}" \
      dev.ritz.ritz1.sha256="${RITZ1_SHA256}"
