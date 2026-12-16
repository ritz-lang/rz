# z8 under one named compiler, for development. The workspace's real entry
# point is `rz` (`./rz test z8`), which the gate runs under ritz1. The
# targets are phony: Make would otherwise take test/ as an already-up-to-date
# target and run nothing.
COMPILER := ritz0
RZ := ../../rz

.PHONY: build test regen regen-check

build:
	$(RZ) build z8 --compiler $(COMPILER)

test:
	$(RZ) test z8 --compiler $(COMPILER)

# The parser is generated from grammars/z8.grammar; never edit lib/js's
# parser.ritz or tokens_gen.ritz by hand.
regen:
	tools/regen.sh

regen-check:
	tools/regen.sh --check
