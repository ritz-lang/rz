# ritz1 Architecture

ritz1 is the Ritz compiler written in Ritz. ritz0 (the Python bootstrap
compiler) builds it, and it then builds itself (`ritz1`). It
compiles one `.ritz` file to one LLVM IR `.ll` file; clang and ld do the rest.

**This document states no numbers.** A hand-written version said "11
source files, ~13,700 lines" for months after that stopped being true (AGAST
#1827), and a generated block committed here changed with every ritz1 commit,
so every two rooms editing ritz1 conflicted on it (#3896). Measure instead,
from `projects/ritz/`:

```bash
make arch-report    # modules, sizes, import graph and cycles, where each check runs, long functions
```

The gate (`make tools-unit`) holds this file to `tools/ritz1_arch.py
--check`: every module in `ritz1/src` has an entry under
[Module responsibilities](#module-responsibilities), every Sema check is in
its **Checks** list, `ritz1/src` has no import cycle, and every fixed-size
array (`[N]T` field, global or local) is listed in
`tools/ritz1_capacity.toml` with how its N holds: a located error, a
language bound, or a value that can't exceed it. The script's
docstring states the rules and the counting rules; `tools/test_ritz1_arch.py`
pins them.

## Pipeline

`main.ritz` drives one compile. In order (`fn main` in `main.ritz`):

```
input.ritz
  │ fn_cache       check_source_unchanged: if the sig file records this source,
  │                this compiler and unchanged imports, reuse the .ll and stop
  ▼
[lex]       lexer.ritz scans tokens longest-match (lexer_scan_gen's generated
  │         keyword and operator matchers), tracking indentation
  ▼
[parse]     parser_gen (generated recursive descent) calls ast_helpers to
  │         build the AST (ast). Errors are located via diag.
  ▼
[entry]     main_abi: check the file's `main` (§5.7); a Span main or one
  │         with no return type is renamed `__ritz_main` and gets the Ritz
  │         adapter `main(argc, argv, envp)`, parsed in as if written
  ▼
[imports]   main.resolve_imports: find each import next to the importer or on
  │         RITZ_PATH, lex+parse it (or read its cached interface text),
  │         strip it to its interface, merge it into the one Module.
  │         Re-parse once if type aliases / pending array lengths need it.
  ▼
[named]     named_variants: a struct variant's named pattern and literal
  │         become their positional forms (#4187)
  ▼
[pre-mono checks]  impls on unknown/built-in types (main), async_trait (an
  │                impl's method is async exactly when its trait's is),
  │                binder_check, name_check (on the source, async bodies
  │                as written), async_check (a bare call to an async fn or
  │                async method is refused, §16.2), type_name_check,
  │                reachability — judged once per generic fn, used or not
  ▼
[monomorph] generic_infer fills in type args from call arguments;
  │         monomorph specialises generic fns/structs and (with
  │         struct_index) rewrites `m[k]` on a struct into its Index call
  ▼
[async]     async_lower: each concrete `async fn` (a free fn, an impl's
  │         method, a generic's instance) becomes its `<f>$Future` struct,
  │         constructor and `<f>$poll` state machine, and every `await` is
  │         lowered; async_cycle refuses an async fn that awaits itself.
  │         async_source keeps each async fn as written, for Sema alone.
  │         value_cycle then refuses a type that contains itself by value
  ▼
[sema]      sema_walk runs the checks registered on Sema (sema, sema_type,
  │         must_use, generic_method, field_slot, ...) over exactly the
  │         fns the emitter will lower. Any error stops here.
  ▼
[emit]      emitter.emit_module lowers each fn to IR text through the
  │         emitter_* modules, still running the checks that have not yet
  │         moved to Sema (see "Known structural debt")
  ▼
output.ll   + a sig file (fn_cache) for the next run's fast path
```

### Imports: declare vs define

Imports are not inlined. `parse_program` marks every fn parsed from the input
file `is_local = 1` before imports are merged; imported fns stay
`is_local = 0`. The emitter `define`s local fns and `declare`s imported ones,
so each `.ll` holds only its own file's bodies plus its own copy
of each monomorph instance those bodies reach (`emitter_demand`). Each import is cut to its interface as it
loads (`strip_to_interface`): bodies are kept only for generic fns and methods
the importer may instantiate, and for async fns and async methods (their
locals lay out the future the importer allocates), so a body-only edit to an import does not change
the importer's IR. An import may be read from its cached interface text
instead of its source (`module_text`, `fn_cache`); on a miss ritz1 stores
that text itself (`iface_text`).

## Where state lives

A module has no `var` of its own (STANDARD.md S-ORG-4). What a pass must
remember is a field of the context whose life it shares, and a fn that reads
it takes that context:

| Life | Context |
|---|---|
| the compile: the parse and what later passes read of it | `ParseCtx` (`paths`, `diag`, `decl_notes`, ...) |
| monomorphisation through emission | `MonoCtx` |
| the checking phase | `Sema`, one field per check (`check_state`) |
| one emitted module, one fn, its errors, its drops | `EmitterState`'s `ir`, `fcx`, `diag`, `own` |
| one pass alone | a struct the pass makes (`AsyncLower`, `GiWalk`) |

What the command line asks of emission is `EmitOptions`, passed to
`emit_module`. The two exceptions belong to the process, not to a compile:
`compile_arena`'s Arena and the module name `out_of_memory`'s malloc hook
reports. `ritz1_text_ratchet.py`'s `globals` column pins them.

## Where a new check goes

A semantic check (a rule that refuses a program) goes on **Sema**, never on
the emitter (AGAST #3462, #1816; LARB review/5 ritz1 N1):

- Write it as `pub fn <rule>_check(sm: @&Sema, ..)` in its own module
  (`must_use.ritz` is the pattern).  It reads the AST only.  Use
  `sema_find_fn` / `sema_call_fn` / `sema_is_local` to resolve names, and
  `sema_error_at` to report a located `error: file:line:col: ...`.
- Read types from Sema, not the emitter (AGAST #3501).  `sema_find_local`
  gives a local's declared type (`SemaVar`), and `sema_expr_ty` /
  `sema_expr_type` (`sema_type.ritz`) type an expression, `TypeKind.Unknown` when
  Sema can't say: treat that as bool_check treats `BoolKind.Unsure`.  A bool is
  `TypeKind.Bool` there, not the emitter's i64 slot.  A shape your check needs
  that Sema leaves unknown goes into `sema_expr_ty` first, and
  `RITZ1_SEMA_PROBE=1` (`sema_probe.ritz`, pinned by
  `ritz0/test_ritz1_sema_type.py`) must still report no mismatch with the
  emitter's typing on the matrix corpus.
- Call it from the walk in `sema_walk.ritz`.  main runs `sema_check_module`
  after monomorphisation and before `emit_module`, over exactly the fns the
  emitter lowers, and stops on any error.
- Do not add a `pub fn *check*(s: @&EmitterState, ..)`.
  `tools/test_ritz1_emitter_check_freeze.py` fails on a new one: every
  emitter-side check has moved (#1816), so the freeze is the grep being
  empty and its allowlist is deleted.
- Import no `emitter*` module (AGAST #3513).  A pure helper the emitter
  also uses (`name_eq`, `find_field_index`, `user_enum_index`, ...) lives in
  `ast_query`; move another one there rather than importing `emitter_core`.
  The same freeze test fails on a `sema*` module importing an emitter module,
  and on a Checks module doing so unless
  `tools/ritz1_check_emitter_imports.allow` names it (the modules still on
  `EmitterState`; that list only shrinks too).

## Module responsibilities

Each module's header comment is the authority on its rules; this is the map.
Sizes and imports are in `make arch-report`. Every module in `ritz1/src` has
an entry here, and every entry names a module that exists (`--check`).

**Front end**

| Module | Responsibility |
|---|---|
| `tokens_gen` | Token kinds and the `Token` struct. Generated from `grammars/ritz1.grammar`. |
| `lexer` | The lexer: a direct-coded scanner (longest match, a keyword beating an identifier of the same text), indentation and bracket tracking, string escapes. No NFA since #1821; renamed by #3887. |
| `lexer_scan_gen` | The grammar's keywords and operators as direct-coded matchers. Generated; ritzgen refuses a regex token `lexer` does not implement. |
| `parser_gen` | Recursive-descent parser. Generated. |
| `ast` | AST node structs (`Expr`, `Stmt`, `FnDef`, `StructDef`, `Module`, ...) and kind constants. |
| `ast_helpers` | AST constructors the grammar's actions call, the parser arena, type-alias and array-length folding, and AST queries used everywhere downstream. Hand-written (see below). |
| `builtin_types` | The built-in types (`Span`, `StrView`, `Option`, `Result`) and the ritzlib module declaring each: `monomorph`'s impl refusals and `type_twins`' kept name read it. |
| `field_repeat` | A field name declared twice in one struct or struct-style variant, refused at the second (§9.1); the struct and variant actions call it. |
| `ast_expr_syntax` | The grammar's expression actions: binary chains, casts, postfix, struct literals, numbers, match patterns, and the `TypeRef` the parser builds types into. Split from `ast_helpers` (AGAST #1818), which `pub import`s it. |
| `ast_type_syntax` | The grammar's type actions: fn-pointer types, type aliases, array-literal lengths, generic instance sites, tuple types. Split from `ast_helpers` (AGAST #1818), which `pub import`s it. |
| `const_fault` | Why an expression has no constant value (`ConstFault`), and the words an error gives for it: ritz0's `ConstEvalError` texts. The integer and float folders answer it in place of a value. |
| `const_float` | The value of a float const: its initializer folded as an integer expression when it is one, else at f64 (float and integer literals and consts, unary `-`, `+ - * /`, casts), with a cycle guard. Read by Sema's and the emitter's typing, every use site and the global initializers. |
| `tuple_scope` | Which tuple types are templates: each spelling judged against the type parameters in scope in the item that spells it, and settled to a registry entry of its role, at module end. |
| `ast_stmt_syntax` | The grammar's statement actions: inline assembly, lvalue assignment and the statement wrappers. Split from `ast_helpers` (AGAST #1818), which `pub import`s it. |
| `child_block` | The trailing child block (LANGUAGE_SPEC §7.12): the grammar's action that desugars an expression statement's indented block into a `var`, its `add_child` calls and the node as the value. `ast_helpers` `pub import`s it. |
| `comparison_chain` | A run of comparisons (LANGUAGE_SPEC §7.2): the grammar's actions that make `a < b < c` into `a < b and b < c` with `b` shared (`Expr.shares_left`), or refuse it. `ast_helpers` `pub import`s it. |
| `ast_query` | Pure queries over the AST, the enum tables and the type table (`name_eq`, `find_field_index`, `user_enum_index`, `mem_builtin_of`, ...): no `EmitterState`, no Sema. Moved out of `emitter_core` by #3513 so Sema and the checks import no emitter module; `emitter_core` `pub import`s it. Also the data-only types the Sema checks type their places from (`LocalVar`, `OwnPath`, `ArrayDims`) and the pure helpers that fill them (array dims, local placement, struct pointer levels), moved there by #4319 and #4391. |
| `carrier_tags` | The tags of a built-in `Option` / `Result` instance, read off the program's declaration of the enum when it has one, else ritzlib's order: `carrier_tag`, `null_tag`, and `tag_of_sel` for a payload selector. Construction, match tests, `?`, `is_*`, unwrap and drop glue take their tags from here. |
| `match_place` | Whether a match arm writes the place it matches (§8.2): `ref_value`, `view_life` and `emitter_match` ask it before a payload keeps its place in the scrutinee. AST only. ritz0's twin is `match_place.py`. |
| `unreachable_call` | The built-in `unreachable("why")` (LANGUAGE_SPEC §19.2): `unreachable_call_is`, which `reachability`, `tail_value` and `emitter_match` read to make a call to it diverge as `return` does, and `unreachable_misuse` for its message's shape. The twin of `ritz0/unreachable_call.py`. |
| `types` | The one table of primitive type facts (AGAST #1889): LLVM spelling in memory and as a value, store size, alignment, bit width, signedness, Ritz name, name→kind. Struct/enum kinds answer "unknown"; the emitter's struct table sizes them. Also the one definition of the compiler-supplied `{ ptr, len }` view (AGAST #4545): `view_struct_new` builds it and `view_ptr_name` / `view_len_name` expose its field names, so the emitter's fallback, Sema's copy, monomorph's `Span<T>` template and `v[lo..hi]` lowering cannot drift. |
| `out_of_memory` | A refused allocation as a named error: `out_of_memory_report_for(module)` installs ritzlib's malloc hook, and `out_of_memory_exit()` (the arenas call it too) writes "error: ritz1: out of memory compiling <module>" straight to fd 2 and exits 70, instead of going on with a null. |
| `compile_arena` | The compile's Arena: `compile_new<T>`, `compile_new_n<T>` and `compile_keep` for what a pass builds after the parse and keeps until ritz1 exits (a cloned or synthesised node, a made-up name, a side table's header). Chunked; nothing on it is freed one by one. Scratch that dies with its pass is a `Vec` or a `String` instead. |
| `path_memo` | A compile's remembered filesystem answers, in maps its contexts own: `PathMemo` (canonical paths, resolved imports, and each source's text and interface text as first read, `ParseCtx.paths`) and `SymbolKeys` (each file's symbol key, each directory's real path and each real directory's walk up to its package or root, `ParseCtx.paths.keys` and `SymTab.file_keys`). Also the import resolver's inputs and record: the `--dep` and `--source-root` lists, the files merged, and what was read and missed (`DepRecord`). Answers hold for the compile and live on its Arena. |
| `decl_notes` | What the parser notes of each type and gated-out fn it parses (`ParseCtx.decl_notes`), kept or not: data only, judged by `struct_variants` and `type_twins`. |
| `diag` | Located diagnostics: one `<file>:<line>:<col>: error: <message>` line per error, placed by the state in `ParseCtx.diag` (the fn being checked, the input's path), with an instance's `instantiated here` notes. |
| `async_lower` | `async fn` / `await` lowered, AST to AST, to a state machine (`<f>$Future`, `<f>`, `<f>$poll` on the fn's flattened name; `async fn main` polled by a sync `main`). Run by main once, after monomorphisation, so every fn it lowers is concrete: a free fn, an impl's method, an instance of a generic fn or of a generic impl's method. The async fn becomes its future's constructor in place; its poll is a free fn that names it (`FnDef.poll_of`), from which the emitter makes the poll's symbol and linkage. The futures it awaits share the field `__awaited`, of the overlaid struct `<f>$Awaited` (`StructDef.overlaid`): one is alive at a time, the one whose resume state `__state` names (`StructField.held_in`), which is how `ownership`'s glue knows what a suspended future drops. |
| `async_typing` | What the async passes know before anything is rewritten, as records both read: the module's async fns and methods by flattened name (`AsyncLower`, `AlAsync`), an async fn's params and locals with the types a future's field needs (`AlFn`, `AlLocal`), and the states, renames and move marks the lowering fills in as it goes. |
| `async_await` | A receiver's type and what an `await` awaits: the struct a receiver expression is, from the declarations in reach (a local, `self`, a field path, what a declared fn returns), and from that `al_awaited`: an async fn's or async method's future, a held future, a poll source, or a receiver it cannot type, which is a located error (in an async fn a receiver that is no place is one too). Also the type an untyped `let` takes from its value (`al_infer`). |
| `async_analysis` | The walk over one fn that declares its locals, counts its await points and checks each poll source as it is met (`al_fn_locals`, `al_an_stmts`); and what a `match` arm binds, typed from the scrutinee's enum and brought into scope for the arm's body (`al_scrut`, `al_arm_scope`), so a binding is a typed receiver and never taken for a local of the same name. |
| `async_scan` | Questions of a statement the lowering asks before it rewrites it: does it hold an `await`, a `break` / `continue`, a `return`, a mention of a name; does a local cross a state boundary. Pure reads of the AST. |
| `async_interp` | Has `interp` parse the placeholders of every print literal in an async fn's body before the lowering reads it, so a `{name}` is an operand the lowering renames and scans with the rest. |
| `async_names` | Gives each local of an async fn a name no other local or param of the fn has (`msg$1`), and its mentions with it, before the lowering reads the body: a future has one field of a name, so the passes after it keep a record per declaration by keeping one per name. |
| `async_slot` | Who owns a move-only value an async fn holds. Such a value lives in a slot of the future beside a `__live$<name>` flag: a store sets the flag, a mention that moves the value out is a call of `<T>$.take` (so its result is a temporary the emitter moves or drops), the block's exits drop a slot that still holds one, and the future's generated `Drop` drops what is live when the future itself is dropped. A move-only field of a slot's struct is a part of it: moved out by itself it is a call of `<F>$lift`, which sets the part's `__gone$<name>$<field>` flag, and the slot's drop then drops the parts still there. Decides which params and locals are slots, and builds the helpers, the future's fields and its `Drop`. |
| `async_bind` | What an arm keeps of a `match` whose arms run in more than one state: each binding in a `__bind$K` field, moved in as the match is entered (a match that owns a move-only scrutinee, with what the pattern leaves unnamed held as long as the match), or a reference into the place (a lending match, `match @&place`), where nothing is moved or dropped. |
| `async_moves` | Which mentions of a slot move its value out, read off the source before it is rewritten, at the positions own_check moves a binding and along the same paths (a fork joins what falls through it; `return`, `break` and `continue` end a path; a loop's next pass and what follows a `break` see what was moved). A slot's part is followed as the slot is, so the rest of a slot stays usable after one field leaves it. Refuses a use after a move, a second `await` of a held future whose result is move-only, and a move into a poll source's operand, none of which Sema can see behind the poll's pointer. |
| `async_check` | The bare-call rule (§16.2) for async fns and async methods, before monomorphisation so a generic's body is judged once, used or not (a bound's method is async when its trait declares it so), and again per instance after it; and the built-in `Future` / `future_poll` declared where the module names them. |
| `async_cycle` | An async fn whose future would contain itself: a cycle in the graph of which async fn awaits which (`AlAsync.awaits`, recorded as each fn is analysed), reported at an await on the cycle, per instance. |
| `async_trait` | A trait's `async fn` and its impls agree: an impl's method is async exactly when the trait's is, refused at the impl's method. Run by main before monomorphisation. |
| `boxed_future` | `box_future(f(..))` (§16.6): after `name_check`, each becomes the call of a companion fn `f$boxed` that answers a `BoxFuture<R>` (a method's is a method of each impl that declares it async), so every later pass judges it as a call. `async_lower` has it give each concrete companion its body, which builds the future in a heap block in place, and the fn that drops one where it stands (`FnDef.unboxes`, `ownership`'s `own_drop_param_place`). |
| `async_source` | Each async fn as written, for the checks that read a fn's bindings and paths (`view_life`): copied whole before `async_lower` touches it, a sync fn of the declared result type on `Module.sources`, each `await` the expression Sema types (`g(args).__result`, `fut.__result`, a poll source's `Some(v) => v` match). Sema walks the copies last, on a clean module, and skips `view_life` on a poll; nothing emits them. |
| `async_try` | `?` in an async fn (AGAST #5022): before `async_lower` builds the state machine, each `e?` in an async fn's body becomes the §14.2 match (`Ok(v) => v`, `Err(e) => return Err(e)`; the `Some` / `None` form for an Option-returning fn), in place, so its `return` is the future's Ready through the active defers. Its first arm carries the declared result type, which `emitter_try_check` checks the scrutinee's carrier against. |
| `async_tuple` | `let (a, _, b) = v` in an async fn: where the body awaits, a `let` of the tuple and one per element, each a field of the future like any other local; elsewhere the names are only typed, so `await a.step()` finds its method. |
| `async_ast` | `async_lower`'s node builders and names: the AST nodes the lowering writes (`self.<field>`, `let`, `if`, a call, a generated fn) and the names it makes (`<f>$Future`, `<f>$poll`, the poll's `self$`), a poll source's match (`Some(v) => v`, `None => return false`). Leaf code, reading only `ast`. |
| `named_variants` | A struct variant's named forms (§10.3, #4187): `V { b, a } =>` gets its bindings in field order and the literal `V { a: 1, b: 2 }` becomes the call `V(1, 2)`, in place, from the forms the parser noted (`named_form_note`); a missing, unknown or repeated field is refused at the name. Run by main once, after imports merge. |
| `interp` | Parses one `{expr}` placeholder of a print string: re-enters the lexer/parser for its text. Called by Sema (`interp_check`, which notes each parse on its literal as `Expr.interp`) and by monomorphisation through `MonoCtx.interp_parse` (set by `main`); no emitter module reaches it (AGAST #4697). |
| `interp_text` | The placeholder text rules every pass shares: where a placeholder is (`interp_next_slot`, `interp_match_brace`), its spec, which call's literal is split (`interp_split_literal`), and Sema's parse noted on it (`interp_parsed_at`). Imports no parser, so the emitter reads placeholders through it (AGAST #4697). |
| `interp_check` | Sema's pass over a print literal's `{expr}` placeholders: each one parsed (`interp`) and noted on the literal, and judged as a written expression is (the **Checks** entry). Called by `sema_walk` after `call_check_call`. |

**Driver and caching**

| Module | Responsibility |
|---|---|
| `main_abi` | The program entry ABI (§5.7, AGAST #200): which shape `main` is, its three refusals, and the text of the adapter and span runtime (byte-identical to ritz0/main_abi.py). main.lower_main parses that text into the file's module before its fns are marked local. |
| `import_paths` | The path an import names: the candidates tried in order (`--dep`, the source roots, the importer's directory, `RITZ_PATH`), and the key a file is known by. |
| `module_text` | One file's text and tokens (`ModuleText`): its source or its cached interface text, lexed once, and the parse of them. |
| `closure_scan` | Reads the import closure once, before the parse: outlines each file from its tokens, then settles what one file's parse needs of another's (type aliases, the integer consts array lengths name, the twin renames) in dependency order. |
| `main` | CLI, the pipeline above, import merging, duplicate fn/const detection. |
| `keep_one` | After the merge, each fn name and each global name is cut down to the one the input sees: its own, else the `pub` one, else the first (§15.2). The fns are read once into places and name groups, so a name is decided without a walk of the list; names are decided in the order of their first private fn. |
| `name_index` | `NameIndex<T>`: the values recorded under each name, in the order recorded, found from the name's hash. How the passes ask the merged program's lists "which of you has this name" without walking them. A zeroed one is empty, so `ParseCtx` holds them without set-up. |
| `newest_text` | `NewestText`: the newest text that holds an address, by a binary search over runs that do not overlap. How `src_text_of` finds the source a name in the AST is a view into. A zeroed one is empty. |
| `enum_names` | The program's enums by index, by name and by variant (`enum_find`, `enum_node_at`, `enum_of_variant_unique`, `generic_enum_of_variant`), from indexes kept in step with the `program_enums` chain: built again when its root changes, extended when it grows. Also the variant views a file's bare variants are judged by (§15.3). Split from `ast_helpers`. |
| `impl_names` | The module's impl blocks by the type they are for: a method by its `Type_method` symbol (`impl_method_by_symbol`), a type's method (`impl_method_of`), whether a type has a `Drop` (`impl_has_drop`). Split from `ast_query`, `sema` and `ownership`, which walked every block. |
| `same_decl` | Which same-named types, traits and consts of the closure are one definition: the same text, whose every name means one declaration (§15.3). |
| `seen_names` | Which of some names each module sees (§15.1): its own, its imports' and what those `pub import`, from one read of each module's names. `type_twins` asks it which of the enums that share a variant name each file sees. |
| `fn_conflicts` | One definition of a fn name in any one file's namespace (§15.3): `check_fn_conflicts` checks an import's fns against the fns of their names already merged, `check_fn_dups_in_file` one file's against each other. Split from `main`. |
| `const_owner` | Which objects hold a const's data: the object of the file that declares a const table or struct const, read or not (lowering it is what checks its value), and any other object whose code reads it. Each copy is the object's own `internal` data, under a symbol carrying the declaring file's hash (`EmitterState.const_symbol`), so no object links to another's. |
| `body_names` | The names a fn's body uses that are not its locals, each with where it is and what it is used as, print placeholders included on request. `name_check` and `private_fn` read it. |
| `private_fn` | keep_one's keep_one_fn moves a private fn that must stay beside another file's fn of its name to `__priv_<file tag>_<name>`, renaming its file's calls with the locals' scopes (a local shadows a fn), so an imported generic's instance, and an imported async fn's body lowered again for its future's layout, reach their own file's fn (§15.2, #1858). `FnDef.written` keeps the symbol. |
| `fn_cache` | Sig file per source: a snapshot of emitted IR plus what it depends on; the no-op rebuild fast path. |
| `iface_text` | The interface text an import is parsed from (`<t>.rzi.ritz`), built from the tokens on a miss, byte-identical to ritz0's (module_interface.interface_text), and stored atomically; fn_cache's sig records imports by it, so a body-only edit of an import keeps the fast path (AGAST #2113). Its store key is `ritzlib.sha256`'s digest, the same one ritz0 writes. |

**Generics**

| Module | Responsibility |
|---|---|
| `generic_infer` | Infers a generic call's type args from its arguments, then from the slot it fills (LANGUAGE_SPEC §4.4). |
| `monomorph` | Specialises generic fns, structs and impls per instantiation. |
| `mono_clone` | Monomorphization's cloning: a generic fn, struct or impl method copied with its type parameters substituted. Nothing in `monomorph` calls it; `main` and the generic call sites import it (AGAST #1818). |
| `param_pass` | The order `mono_clone` binds a multi-parameter template's arguments in, one parameter per pass: placeholders first when an argument spells a parameter's name, so a user type `E` is never taken for `Result<T, E>`'s `E`. |
| `struct_index` | `[]` on a struct through `Index` / `IndexMut` / `IndexSet` (§7.8). |

**Checking phase (Sema)**

| Module | Responsibility |
|---|---|
| `sema` | The `Sema` context: typed scope, name lookup, error reporting. |
| `check_state` | What the checks keep while they walk, one struct per check, each a field of `Sema` (`own`, `loans`, `rv`, `calls`, `floats`, `arms`, ...), and `SemaProbe`. Data only (but for `ArmWalk.land`, which files an arm's slot), so `sema` can hold the fields and each check its rules. |
| `sema_type` | Types an expression from the AST and Sema's scope alone, including what `x[i]` holds (the through-index views' type facts, in `emitter_types` since #1818: a Vec, Span, String or `*[N]T` element, an `[N]*T` element's pointee). |
| `written_type` | The type an expression has as the source writes it (`@[3]S`), as a `TypeRef`, and its spelling: what a diagnostic names a type by. |
| `sema_walk` | Walks the module and calls each Sema check. |
| `addr_deref` | Makes each `*(@q)` / `*(@&q)` of a pointer or reference `q` the node `q`, once every check has run, so the emitter types it by the binding, field or element that holds it. `sema_type.through_addr_deref` is the rule; Sema's typers read through it. |
| `sema_probe` | Test-only: compares Sema's typing with the emitter's (`RITZ1_SEMA_PROBE`). |
| `struct_cast` | `as` between two different struct types is refused (§7.5, LARB R72, #4000). |
| `operator_trait` | The traits an operator on a struct goes through: `Add`, `Sub`, `Mul`, `Neg` and their methods (§7.13). |
| `operator_call` | An operator on a struct rewritten into the method call it means, and what an operator impl may say (§7.13). |
| `struct_operand` | A struct is no operand of an arithmetic, bitwise, shift, ordering, `==` / `!=` or unary `-` / `~` operator (#6548), nor is an enum, which `==` / `!=` compares only with its own. |
| `wrapping` | `+%` / `-%` / `*%` are integer operators: a float or pointer operand is refused (LARB R63, §7.1, #3486). |
| `pointer_sum` | Makes each `i + p` the node `p + i`, before any check reads its statement, so typing, stride and load all read the pointer off the left operand. `Expr.right_first` keeps the source's evaluation order; what follows moves, borrows or emission reads the operands through `Expr.first_operand` / `second_operand`. |
| `ptr_arith` | Pointer arithmetic is `*T ± int`, `int + *T` and `*T - *T`: any other arithmetic operand that is a pointer or reference is refused (§7.1, #4657). |
| `intrinsic_check` | The x86 / SIMD intrinsics' table: each one's arity and operand types, refused in ritz0's words (#4657). |
| `view_type` | `view_life`'s types: whether a type is a reference, a view or may hold one, what a view-typed value views, and whether a place can hold that or surely owns it (§13.5). |
| `own_type` | Which types are move-only, over the module Sema is walking: `ownership`'s rules asked of a name or a field, for `own_check`, `view_type` and `init_note`. |
| `view_state` | What a fn's bindings borrow at one point of `view_life`'s walk, and how two paths' states join (§13.5): data only. |
| `init_parts` | The parts of a `var` with no initialiser (§13.6) and the set of those a path hasn't written: data only, walked by `view_life`. ritz0's twin is `init_parts.py`. |
| `init_note` | A declared type's part tree, built while Sema's scope knows the type. |

**Checks**

One entry per check module, sorted, with a blank line between entries, so
two rooms editing neighbouring entries touch no adjacent lines and git merges
them (#3896; `--check` enforces all three). An entry states the rule, not
where it runs: `make arch-report` says which checks are on Sema and which
still run mid-lowering on `EmitterState`; the emitter-side ones are all
moved (#1816), and `tools/test_ritz1_emitter_check_freeze.py` holds the grep
empty. A note that belongs to a move goes on that check's own entry.

- `arm_slot` — the value of an `if` / `match` fits the slot the whole lands
  in: a store, a declaration, a return, an argument or a struct-literal field.
  The slot goes down into the arms. Once they are known to agree, each is
  judged by the slot's own checks in the arm's scope; one refusal speaks for
  all of them.

- `array_compare` — a whole array is no `==` / `<` operand.

- `array_member` — an array, or a pointer or reference to one, has no field
  but `len`: `q.b` is refused at `q`, naming its type as written; a base that
  is no name and that Sema types as a by-value scalar has no field at all
  (`1.e5`). Run from `deref_field`'s member walk.

- `async_check` — a bare call to an async fn or async method builds a future
  and drops it: refused where it stands (§16.2), as a statement, a value or
  the value of a typed `let`. Run by main over the whole module before
  monomorphisation, and by `async_lower` over each instance after it.

- `async_cycle` — an async fn can't await itself, straight or through
  others: its future would contain itself. Run by `async_lower` once every
  async fn's awaits are known.

- `async_trait` — an impl's method is an `async fn` exactly when its trait
  declares it one. Run by main before monomorphisation.

- `binder_check` — a local can't take a module value's name, nor a name
  already in scope in its fn. Run by main over the whole module before
  monomorphisation.

- `bool_check` — `bool` is its own type: conditions and `and` / `or` / `not`
  take bool (LARB R4). `bool_kind` is the emitter's copy of its inference.

- `call_check` — a call's arguments fit its callee: its count, each argument's
  kind, and what a pointer or array argument points at ("argument N of `f`
  has the wrong type", AGAST #4173; an array on either side is `ca_array`'s,
  which names both types), and what a bare argument to a `:&` param
  is (a temporary, a misfit, a place through an `@T`: AGAST #4244; the emitter
  keeps borrow_arg_kind only to lower a borrowed place to its address). And
  every name ritz0's resolver judges, in its words ("Unknown identifier"): a
  bare name, a store's target, and the base of a member or method, which may
  name a value or a type but never a module (§15.3).

- `ctor_enum` — the Option / Result an untyped `let`'s constructors build
  (§4.4). A payload is typed where it is written, its arm's bindings in scope,
  and noted on the AST (`Expr.value_ty_name`, `Stmt.var_ctor_enum`) for the
  emitter. One Sema can't type is refused, never taken for an i64.

- `debug_shape` — how `{x:?}` prints a type with no `impl Debug` (§2.6): one
  type's form (`debug_shape`), and a walk of a whole type for a part that has
  none, the refusal and its path (`debug_need`).  Sema's `print_check` refuses
  by it and the emitter's `fmt_debug` lowers by it.  ritz0's twin is
  `emitter/debug_derive.py`.

- `deref_field` — `.` through a struct's `Deref` / `DerefMut` (§7.7, R17).
  Sema also resolves such a `.` into step calls, each annotated
  (`Expr.deref_step`), before the other checks read the statement; the
  emitter only lowers them.

- `discarded_array` — an array field alone as a statement does nothing
  (#3189). Its receivers are typed by `deref_field`'s `df_member_field`.

- `enum_as_int` — an enum value where an integer is expected (§10.4).

- `field_slot` — a struct-literal field given a struct of another type.

- `float_compare` — an f32 compared with an f64 asks for `as` (§7.2).

- `float_slot` — an integer into a float slot only where exact (§7.5).
  Refused on Sema, which notes an exact unsigned source for the emitter's
  `uitofp` (`float_slot_unsigned`, #3510). `pointer_into_float` still runs
  mid-lowering (#3892).

- `fn_ref_slot` — a reference to a fn fits the slot it lands in: an
  `@fn(..)` / `@&fn(..)` slot takes one only with a signature that fits
  (fn_slot's rule one level up), in fn_slot's words with the reference written
  (an argument in call_check's).

- `fn_slot` — a fn value fits the fn-typed slot it lands in: arity, each
  param and the return, as ritz0's `_types_compatible` (#4310).  A global's
  fn signature and a fn type's `-> *T` / `-> @T` pointee are kept in the AST,
  so those slots are judged too (#4324).

- `for_iterable` — what a `for` can walk: an iterable Sema types as anything
  but an array, a pointer to one or a header is refused there, by its type.

- `generic_method` — a free call to a generic impl's method (R37, §5.4).

- `if_arm_value` — an if-expression arm must end in a value (§6.1, #1613), only where the value is wanted: a match statement's arms are statements (#3980).

- `impl_methods` — a type has one method of each name, across all its impls
  (§12.2): every method of `T` is the symbol `T_<name>`. Run by main after
  `impl_placement`.

- `impl_placement` — an `impl` lives in the type's file (or the trait's) and
  covers every instantiation, `impl<T> G<T>` (LARB R65, §12.2, #3494). Run by
  main after imports merge and before monomorphisation.

- `import_vis` — a plain `import` is private (§15.4, R54, #3891): a name
  that reaches the input only through another module's plain `import` is an
  error at its use, as is one a `pub import t { x }` on the way leaves out.
  main records each loaded module and import edge before merging;
  `name_check` asks `vis_hidden` at each use in the input.
  Over the same tables, `vis_selective_check` refuses a name in the input's
  `import m { … }` that `m` doesn't define, at the name (§15.1, R54, #3467),
  once imports are resolved and before any later pass.

- `index_refuse` — what has nothing to index or no pointer to follow (§7.8,
  R9; #3893): `p[i]` through an `@T` that isn't a buffer, `x[i][j]` /
  `(*p)[i]` of a scalar or a struct without `Index`, `*v` of a value, a whole
  array stored into `p[i]`. On Sema, its locals typed as the emitter's
  (`rs_local`), at every index and `*` the walk visits.

- `interp_check` — a print literal's `{expr}` placeholder is one expression,
  and holds what a written expression may: known names, and no `*v` of a
  value (`deref_value_check`), reported at the literal as ritz0 reports it.

- `intrinsic_check` — the AES-NI, SHA-NI, `simd_add` / `simd_xor` /
  `simd_rotl` and `xgetbv` intrinsics as one table (#4657): each one's arity,
  its operands' names and what they must be (a v4i32, a v2i64, a vector).
  A call that breaks its row is refused at the call, in ritz0's words; an
  operand Sema can't type is left to the emitter.

- `let_check` — `let` immutability: no write or `@&` through a `let`'s place.
  Its place rule (`let_place`) reads either view through a `LetEnv`:
  `ref_value` asks it about an `@x` of a `let` in an `@&T` slot
  (`let_addr_of_own`).

- `literal_slot` — a literal takes its type from its slot (R3). Run on Sema
  (#3510), it annotates the AST for the emitter: a `"..."` in a `*u8` slot
  becomes `c"..."`, and a `/` / `%` records its wider slot (`Expr.slot_type`).

- `must_use` — a discarded call to a `[[must_use]]` fn (§17.8).

- `name_check` — each name the input writes is one it may use (§15.1), a
  generic's body included whether or not the file instantiates it: a name an
  import hides (`import_vis`), then, in a template, one that names nothing
  (Sema's `call_check` says that of every other fn). Run by main after
  `binder_check`, on the source.

- `narrowing` — implicit narrowing in a typed let/var (§7.5). Its rule is also read
  mid-lowering (sizeof), from the emitter's own table of written types;
  float_slot and literal_slot read it on Sema (`narrow_sema_*`, #3510).

- `no_effect` — an expression statement whose value is discarded must do
  something (§6.6, LARB R64, #3492): a literal, name, field, index, borrow,
  `*p`, cast, aggregate literal or operator is refused with its source text;
  `pass` and a whole array place are not this rule's. LARB R69 (#3968,
  #3997): the value of a non-value block's tail and of a statement `if` /
  `match` arm is discarded too, so a do-nothing arm is `_ => pass`.

- `operand_float` — an `if` / `match` operand has the float its arms yield
  (§7.5): `3.0 * (if c then a else b)` with `a, b: f32` is an f32 multiply.
  `sema_walk` notes it on the operand and re-types the operator once the
  operands are walked; `emitter_dispatch` merges the arms at it.

- `operand_int` — an integer `if` / `match` has the widest arm's width and the
  first arm's sign (§7.5), and so does a value read out of it. `sema_walk`
  notes the shape on the merge; `emitter_dispatch` cuts the merged i64 to it,
  and an operator, a cast or an untyped `let` over the merge reads the note.

- `operator_call` — `a + b`, `a - b`, `a * b` and `-a` on a struct that
  implements `Add`, `Sub`, `Mul` or `Neg` (§7.13, `operator_trait`) become
  `a.add(@b)` and so on, in place, as the walk reaches the statement. Later
  checks and the emitter read a method call; `Expr.op` keeps the operator for
  the few that care. It also judges the impls' signatures. ritz0's twins are
  `operator_calls.py` and `operator_rules.py`.

- `own_check` — the move check (§13, #2158), on Sema since #3507: a use
  of a moved value, a move out of a reference, an array element or a global,
  a `:&` param's referent read by value, and a deferred statement checked at
  each exit it runs on. sema_walk calls its `own_check_*` hooks where the
  emitter used to, so the move state flows through the same steps (`if` and
  arm merges, loop shadows, `defer` replays at every exit, match ownership).
  A print placeholder is checked by `own_check_interp`, after `call_check`
  has parsed it (`Expr.interp`), since the statement's own walk runs before
  the parse. Its errors wait until the walk ends and print only if no other check
  failed. It annotates each fn with the bindings that own a move-only value
  (`FnDef.own_binds`), which `ownership` gives drop flags.

- `ownership` — drop insertion (§13.6): drop flags, the moves that clear
  them, glue, temporaries and `defer` lowering. Which bindings own a value is
  Sema's annotation (`FnDef.own_binds`); the check itself is `own_check`'s.
  Each `ret`'s drops are emitted with it, for what is live there (#3508):
  nothing rescans the finished body for them.

- `pass_value` — `pass` has no value (§2.4, §6.1).

- `path_sets` — sets of a binding's path numbers, which `own_check` and
  `ownership` keep: an i32 bitmask up to path 30, past it an entry of the
  compile's interned pool (`ParseCtx.path_sets`).

- `payload_check` — a variant's payload fits its fields: a float is no
  integer (§7.5), so `Json.Number(1.0)`, Number an i64, is refused at the
  value, in ritz0's words, for `V(..)` and `E.V(..)` alike. A generic enum's
  fields are its instance's, which Sema doesn't see: those are not judged.

- `print_check` — what a print literal can't print (§2.6), refused in
  ritz0's words before emission: a `c"..."` with a placeholder, `{x}` /
  `{x:?}` of a value with no impl and no intrinsic or derived form
  (`debug_shape`), and a Writer whose
  sink takes no view.  Only what Sema types for sure; the emitter refuses
  the rest in the same words.

- `ptr_arith` — pointer arithmetic is `*T ± int`, `int + *T` and `*T - *T`
  (§7.1, #4657); any other `+ - * / %` with a pointer or reference operand
  is refused at that operand, in ritz0's typing pass's words. An `@T` local
  under `+` / `-` is the emitter's `refuse_ref_arith`'s (#3037).

- `reachability` — code that can never run is refused. Run by main over the
  whole module before monomorphisation.

- `ref_check` — the reference queries both sides ask; its checks have all
  moved to Sema: §13.5 borrow conflicts to `ref_loan` (#3506), the rest to
  `ref_value` (#3926, #4011). Its place queries (`ref_ty_in`, `ref_view_in`,
  `ref_write_is_shared_in`, `ref_temp_call_in`) are one copy over a `RefEnv`,
  the emitter's locals or Sema's scope; on Sema a binding is read from the
  image of the `LocalVar` the emitter will make for it (`RsNote.loc`). It
  keeps Sema's place typing (`rs_ty`) and per-binding notes (`RsNote`), and
  what the emitter still asks (`ref_ty_of`, `ref_through`, `ref_temp_call`).

- `ref_loan` — a borrow of a place conflicts with an overlapping loan
  (§13.5, R11 / R11a). A loan ends with its holder's block: Sema's blocks
  and match arms (`ref_loan_enter` / `ref_loan_leave`), not the emitter's
  scopes. A place's steps are typed from Sema's scope and notes (`rs_ty`);
  what Sema can't type borrows nothing.

- `ref_value` — `@T` is read-only (§13.3, R1): no write, `@&` or `self: @&T`
  receiver through an `@T`; a reference to a local doesn't leave its fn
  (§13.5, R2). And the slot checks (§13.2-13.4, R1, R5, R42): a reference
  doesn't fit a by-value slot, nor a value a reference slot, nor `@x` or an
  `@T` an `@&T` / `:&` one; an array only fits a slot of its own element
  type and length; a call's temporary isn't a place; `[v; n]` of a move-only
  v. Its places are typed by `ref_check`'s `RefEnv` queries.

- `same_decl` — which same-named declarations are one definition (§15.3,
  #7653): `closure_scan` hands it each type, trait and const another shares a
  name with, as tokens. It groups them by what they say, then splits a group
  while a name in the text means two definitions, and `type_twins` settles the
  result. It also says which `pub` types name something private to their file,
  whose methods' symbols carry the file. ritz0's `decl_names.py` and
  `import_resolver.py` `_one_definition_groups` are the same.

- `sema_index_store` — an index store ritz1 can't lower is refused, not
  miscompiled.

- `slot_kind` — a value whose kind doesn't fit its slot is refused at a
  `let` / `var`, an assignment, a struct literal field, a `return` and a fn's
  tail (#4653): a struct into a scalar or pointer, a scalar, `null` or
  pointer into a struct, a float or `null` into an integer, an int narrower
  than i64 / u64 to or from a pointer. The rule is call_check's
  `slot_kind_fit`, which a call's argument asks too (`cc_kind`: a named fn's
  scalar misfits since #4680, as ritz0 judges no method's); this module says
  it in ritz0's words for each slot. A generic instance's `*T` field carries
  its substituted pointee kind (monomorph's `subst_pointee_field`), so the
  rule sees `w.ptr` as the `*Point` it is. A whole `[N]T` slot (a local, a
  global, `*p`) given an array of another N, or no array, is refused at its
  statement in ritz0's words, and so is a value that is no array where a
  multi-dimensional one, an array field or a row goes. A store through `*p`
  or `x[i]` is judged on the slot `store_slot` types.

- `slot_narrowing` — the same rule at an assignment, a call argument, a
  `return`, a fn's tail value (§7.5, #4081) and a struct literal field
  (#4218), on Sema, at the slots literal_slot visits; a tail is judged where
  the walk reaches it, with its block's `let`s and its arm's bindings in scope.

- `source_name` — a mangled type name as the source writes it
  (`Result$i64$E` is `Result<i64, E>`), for every message that names a type.
  ritz0's twin is `monomorph_core.source_type_name`.

- `store_slot` — what `*p` and `x[i]` hold when they are stored into, on Sema,
  in each form the parser splits an element store into. `slot_kind`,
  `enum_as_int`, `ref_value` and `literal_slot` judge the stored value by it.
  A slot Sema can't name exactly is None, and no check refuses on it.

- `struct_cast` — `as` between two different struct types, by value or
  through a reference, is a located refusal at the `as` (§7.5, LARB R72,
  #4000): build the other struct from the fields. `r as C` with `r` an `@C` /
  `@&C` / `*C` reads a copy of the referent (#3004), and `@c as *D` is a
  pointer cast; both stay legal. A struct is no integer either: `s as i32` is
  refused at `s`.

- `struct_operand` — an arithmetic, bitwise, shift or ordering operator,
  and a unary `-` / `~`, refuse an operand Sema types as a struct by value
  (a local, a param, an element, a `*q`), at the operand, in ritz0's words
  (#6548), or as an enum. `==` / `!=` of a plain struct, and of a fieldless
  enum beside a value of another type, are refused at the comparison; a
  StrView's, a String's and a payload enum's are `refuse_aggregate_eq`'s,
  `+%` is `wrapping`'s.

- `struct_variants` — same-named structs (§15.3, §17.2, #4111): the parser
  notes every struct, `[[target_os]]`-filtered or not, with its target and a
  hash of its tokens; after imports resolve, two differing definitions that
  always coexist (no gate, or one target), or a gated one beside an ungated
  one on its own target, are "Conflicting struct definition" as in ritz0.
  Two files' are twins, `type_twins`'s; enums, aliases and traits are noted for it.

- `tail_value` — a `-> T` fn must not reach its end without a value. Its
  divergence walk (`tail_stmts_diverge`) is also read by `reachability` and
  `emitter_stmt`.

- `trait_bound` — a type parameter's bound `<T: A + B>` (§11.5, LARB R55,
  #3469): an unknown trait at the bound, and each of monomorph's instances
  (fn, struct, enum, and a generic impl's on its type) needing an impl of
  each trait, exact or through a generic impl, at the argument as first
  written (ast_helpers' `GenericUse` notes) or the inferred call.

- `type_name_check` — a written type name must name a type: "unknown type
  `Nope`" at the name (#3932). Run by main over the whole module before
  monomorphisation; `type_named` records where each name was written.

- `type_twins` — types follow the fn rule (§15.3, #4609): two definitions of
  one struct, enum, alias or trait name conflict only in a module that sees both
  (`import_vis`; a non-`pub` one is seen only in its own file, #4963; a
  selective import brings in only what it lists), in
  ritz0's words; otherwise the one the input doesn't see (or, beside a
  built-in's ritzlib declaration such as `struct Span<T>`, the other one:
  `builtin_types`) is renamed `Name__<hash>` in the tokens of the files that see it, before they are parsed, its
  methods keep their `T_m` symbols, and a bare variant is judged over the
  enums its file sees. A trait and a type of one name are two names, settled
  apart, and a rename respells its own kind's name alone: a name is a
  trait's after `trait`, in an impl's trait slot and in a bound.

- `value_cycle` — a struct or enum may not contain itself by value
  (§9.1, #6782): "`A` contains itself by value through `b`", at the field's
  type. Run by main after monomorphisation (so `W<A>` inside `A` is seen)
  and before Sema, whose walks over a type's parts end only on a finite
  type.

- `view_life` — a view read after the local it borrows from was dropped,
  moved or reassigned (§13.5, #6246); a fn's value that views one of its own
  locals or by-value parameters (§13.5); a local read before every path has
  written it (§13.6). Hooks note each node's view class while Sema's scope is
  live; after the move check, a second, flow-sensitive walk of the fn's body
  (loops re-walked to a fixed point) mirrors ritz0's `view_life.py`. An async
  fn is walked as written, by its copy (`async_source`), not as its poll. Its
  errors are printed after the move check's.

- `wrapping` — `+%` / `-%` / `*%` wrap an integer: a float or a pointer
  operand is refused where the source wrote the operation (LARB R63, §7.1,
  #3486). The parser keeps the plain operator with `Expr.wrapping` set, so
  every other pass reads it as `+`.

**Emitter**

| Module | Responsibility |
|---|---|
| `emitter` | `emit_module`, `emit_fn`, impl methods; post-passes over the emitted IR text. |
| `emitter_consts` | Module-level data: global initializers, integer const resolution, the values of const tables and struct consts. Split from `emitter` (AGAST #1818), which `pub import`s it. |
| `emitter_const_link` | The head of a const's global (`@SYM = internal constant <type> `), which `emitter_consts` follows with the value. One function writes the type for every kind of const. |
| `emitter_linkage` | The linkage a defined fn gets (LARB R45): external for what another object may call, one-definition for a generated `pub` `E__from` and an async fn's poll fn, `internal` for the rest. `fn_is_own_copy` names the instances and generated `E.from`s, which every object that uses one defines. Split from `emitter`. |
| `instance_share` | One symbol for one instance: the last pass over the finished IR. Each instance `emit_fn` marked becomes `linkonce_odr` in a COMDAT group, under its written name and a digest of its code and all of its object it reaches, so objects with the same code share a symbol and the linker keeps one copy. An instance that reaches an object-local variable stays `internal`. |
| `emitter_demand` | An instance is lowered where the object's IR names it, and an enum's generated `E.from` likewise: `emit_module` holds each one back (`Demand.hold`), writes the fns the object defines for others, then lowers the held instances the IR written so far names (`Demand.next`), until none is new. The IR is the record of what is reached, so a call the compiler writes itself (a drop, an index) counts like any other. |
| `emitter_core` | `EmitterState` and its four parts (AGAST #4697: `IrBuf` the module's IR and what it must define at its tail, `FnCtx` the fn being emitted, `SymTab` the module's symbols, `Diag` what was reported), struct-aware type→LLVM mapping over `types`, local/struct/fn lookup, IR text helpers, member-access GEPs. Imports no emitter module above it (AGAST #1818), so it sits below the emission modules: a fn that needs one belongs in `emitter_types`. |
| `emitter_types` | What an expression's type, struct, pointee or element is, asked before it is emitted: the expression typing the old `emitter_core` did, the through-index views (the old `index_through`), and the method-callee and deref-pointee lookups (AGAST #1818). It reaches no emission module, so it and the Sema-side checks that read it sit below the emission modules. |
| `emitter_abi` | How a struct or array crosses a call: sret returns and byval params (AGAST #1730, #1739, #2306, #3181), their attributes, and the deferred large-struct loads and copies. Above `emitter_core`, below the emitter modules (AGAST #1818). |
| `emitter_dest` | Destination passing: a consumer offers its storage (a new local, the return slot, a literal's field) and the call, constructor or arm that makes a large value builds it there. Above `emitter_abi`, below the emitter modules. |
| `emitter_call_lower` | The call path's parts that never recurse into `emit_expr`: argument and receiver place facts, arg conversions, `sizeof`, enum payload shapes, builtin method pieces, the `CALL_INTRINSICS` table. Below the emission modules (AGAST #1818). |
| `emitter_decl` | `let` / `var` typing and placement: what a declaration's slot is (the `decl_infer_*` phases, the `infer_*_let` views), tuple bindings. Below the emission modules (AGAST #1818). |
| `emitter_stmt_parts` | Statement lowering that never recurses into a statement or expression: `for` headers and element slots, if / match arm phi types, array and N-D row copies. Below the emission modules (AGAST #1818). |
| `ir_operand` | What the text of an IR operand says: the digits of a register after `%.`, and whether it is the base of a GEP or the pointer of a load / store. The decisions behind the `format_into` sink, on StrViews alone so a unit test states them (AGAST #4696). A leaf module. |
| `text_bridge` | The older `*u8` text APIs read as StrViews: the `(out_name, out_len)` lookups (`named_by`) and the null view `no_name()`. The type and attribute spelling tables return StrViews themselves (AGAST #4922). A ported file calls these instead of carrying a `*u8`; each goes when the API it reads is ported (AGAST #4696). |
| `payload_check` | A float value in an integer field of a variant's payload, refused on Sema (the **Checks** entry). |
| `payload_type` | A variant payload of another type than its slot: an integer local given to a struct or enum payload (`Err(e)` with `e: i64` in a `Result<i32, Errno>`) is refused at the argument, in ritz0's words, before `store_variant_value` stores it. |
| `emitter_ir` | Typed IR builders (casts, load/store, alloca, branches): the spelling of an instruction lives here, not at each site. A builder that defines a register takes the emitter and allocates it with `next_reg`. Imports only `emitter_core`, so it stays below the emission modules. |
| `emitter_debug` | The module's debug metadata: a compile unit and source file, a `DISubprogram` per fn, and a `DILocation` per statement, which `emitter_core`'s `out_append` attaches as `!dbg` on the statement's instructions so clang writes DWARF 5 `.debug_line`. Renders the records at the module tail. Above `emitter_core`, below the emission modules. |
| `emitter_seam` | The emit table's wrappers (`emit_expr`, `emit_stmt`, `emit_lvalue_ptr`, `emit_member_ptr`, `emit_expr_into_slot` / `_into_field`, `emit_expr_method`, `emit_array_local_whole_assign`, `emit_nd_array_value_into`): each a call through `EmitterState.emit` (`EmitTable` in `emitter_core`), which `emit_module` wires to the `*_impl` fn doing the work. Statements and expressions nest, so emission recurses; it recurses through here, not through imports, and the emission modules below form no cycle (AGAST #4697). Imports only `emitter_core`. |
| `emitter_try_check` | The try operator's carrier check (§14.2): an Option operand needs an Option-returning fn, a Result one a Result with the same `E`, refused in ritz0's words. Against a return type given as a parameter, so `emitter_try` checks the enclosing fn's and `emitter_match` an async fn's lowered `?` (`async_try`) against the async fn's declared type, not the poll fn's `bool` (AGAST #5022). |
| `expr_enum` | The enum an expression yields and what an `x?` unwraps from one: `resolve_scrutinee_enum`, `try_carrier_name`, and `try_payload_name` / `try_payload_struct` / `try_payload_ptr_struct`. Reads the AST and the emitter's tables and emits nothing. Below `emitter_match` and `emitter_try`, which both ask it. |
| `emitter_float` | The float methods `floor` / `ceil` / `round` / `trunc` / `abs` on an f32 or f64 (LANGUAGE_SPEC §7.12), lowered inline to exact IEEE roundings with no libm call. Below the emission modules: `emitter_expr_call` asks it first for a method on a float receiver. |
| `emitter_slice` | A slice's bounds check (LANGUAGE_SPEC §3.4), ritz0's `emitter/slices.py`: before a range `.slice()` call and before a view literal's fields, `lo <= hi <= len` or a stop through `@__ritz_slice_trap` with the site's file, line and column; the trap and its digit writer, `linkonce_odr` in a comdat each, and the 16-byte site records, at the module's end; the clamp of the builtin `Span.slice`. Below `emitter_aggregate`, which calls it: it imports only `emitter_core`, `emitter_seam`, `emitter_print` and `emitter_decl`. |
| `emitter_expr_access`, `emitter_print`, `emitter_match`, `emitter_try`, `emitter_aggregate`, `emitter_expr`, `emitter_expr_arith`, `emitter_method_recv`, `emitter_expr_call`, `emitter_dispatch`, `emitter_stmt` | The emission modules, in import order: each imports only those before it, and `emitter_seam` for the rest (AGAST #4697). Identifiers / index / member (and the n-d index pointers, spills, struct copies); the `print` builtin, byte-identical to ritz0's output; `match` lowered to an if-else chain; the try operator `x?`, its payload's address for an array store (AGAST #4918); array and struct values written into a place (literals, fills, array-valued `if` / `match` / blocks); member pointers and casts; binary / unary and places; a method call's receiver, by its shape (a local, a call, a chain, `x?`, ...), as the type its impl is looked up in and the `self` it passes; calls and methods; `emit_expr`'s switch over `ExprKind`; statements: declarations, assignment, control flow, `for`. |
| `emitter_asm` | `asm` blocks to LLVM inline asm. |
| `array_len` | The `N` of an `[N]T` an expression names (§3.3), from the declarations alone: the emitter folds `xs.len` to it and `bool_kind` types `xs.len` as an integer. Imports only `emitter_core` and the AST. |
| `bool_kind` | The emitter's bool kind of an expression: bool_check's inference (`sema_bool_kind`), still read by codegen and the emitter-side checks. |
| `frame_limit` | Text scan of a fn's allocas: refuses a stack frame over 8 MiB at its largest local or temporary (#3739). |
| `future_sizes` | With `RITZ1_FUTURE_SIZES` set, lists each future type the object emits and its size in bytes on stderr (`future <fn>$Future <bytes>`). |

### Generated vs hand-written

Three modules carry the `# Generated by ritzgen` header and are regenerated
from `grammars/ritz1.grammar` by `tools/ritzgen` (the generator is itself
written in Ritz); `make -C projects/ritz regen-check` fails if a committed
copy drifts.
`ast_helpers` is hand-written: the generator writes only a stub listing the
constructor names the grammar's actions call, so there is no generated copy
of it to compare.

## Contexts are borrowed, AST nodes are arena pointers

A context (`EmitterState`, `Sema`, `Parser`, `ParseCtx`, `MonoCtx`) is lent as
`@&T`: it lives for the whole compile and is never absent where a fn takes it.
A helper over `EmitterState` in `emitter_core` is a method on it.
`tools/test_ritz1_context_borrows.py` holds both. A struct field that keeps a
context stays a `*T`, since `LetEnv`, `NarrowEnv` and `RefEnv` hold one of two
and leave the other null.

An AST node (`*Expr`, `*Stmt`, `*FnDef`, ...) stays a raw pointer:

- One owner frees it. Nodes come from the compile's arena, which outlives every
  pass; none is freed on its own, so no node pointer can dangle.
- It is a nullable, shared, mutable link. Lists and optional children end in
  null, and a pass annotates a node others already point at, which `@&T`'s
  one-mutable-borrow rule refuses.
- A handle would cost more than it protects: every `e.left` in every pass and
  every generated grammar action would need the node table as well.

New code that looks a node up and may miss returns `Option`, not null.

## Emitter style

ritz1 is written in Ritz, so its emitter reads as Ritz: `emitter_expr_arith` is the
reference, and every emitter file follows what it does (AGAST #4695, #4696; #4766
ported the last one and deleted the old shim).  The old form was one call per
fragment of NUL-terminated `c"..."` text, with a `*u8` for every type name; what
is left of it (`c""` literals, `*u8` parameters) is pinned down-only per file
(`tools/ritz1_text_ratchet.py`, run by `make tools-ratchets`).

**Where the IR goes.** One `Arena` per emitted module (`main.ritz` opens it and
frees it with the module).  `EmitterState.ir.out` is a `String` drawn from it, as is
the entry-block alloca buffer, each sized once to the room it has (`arena_string`):
they never grow, so no block is ever realloc'd or freed on its own, which keeps
the compile valgrind-clean.  An IR that outgrows its buffer stops the compile with
a message; it is never written truncated.

**How text goes in.** The state is itself the `format_into` sink
(`EmitterState.push_bytes`): a whole instruction is one call, text is a `StrView`
literal, and values are interpolated.

```text
# before: five calls, a `*u8` per fragment
emit_str(s, IR_INDENT)
emit_reg(s, left_as_ptr)
emit_str(s, IR_INTTOPTR)
emit_reg(s, left_reg)
emit_str(s, c" to ptr\n")

# after: the instruction, as it is written in the IR
format_into(s, "  %.{left_as_ptr} = inttoptr i64 %.{left_reg} to ptr\n")
```

The sink is where IR text becomes IR: a piece that starts a `ret` drops the live
owned bindings first, and the digits after `%.` are a register operand, noted as
used by the deferred struct loads and the packed-align tracking.  So `%.{r}` is a
register.  A piece with no value in it that a lookup returned (a type spelling) is
written with `s.emit_sv(ty)`, which runs the same `ret` hook.

**Rules for a ported file.**

1. No `c"..."`: a `c""` belongs only at a C boundary, which an emitter file has
   none of.  The fragment shim (`emit_str`, `emit_reg`, `emit_int`, `emit_label`)
   and its `IR_*` fragments are gone; don't bring them back.
2. No `*u8` (or `**u8` out-parameter) in a signature: a name or a type spelling is
   a `StrView`; a message is a `String` built with `format_into(@&msg, "...")`.  A
   lookup that still speaks `*u8` is read through `text_bridge`.
3. An opcode, predicate or type that depends on a kind is a `match` returning a
   `StrView`, not a ladder of `emit_str` arms:

```text
# before: twenty arms, each a call
OpKind.Div =>
    if uns == 1
        emit_str(s, c"udiv i64 ")
    else
        emit_str(s, c"sdiv i64 ")

# after: the table, then one line that uses it
OpKind.Div => if unsigned then "udiv i64 " else "sdiv i64 "
...
let opcode: StrView = int_binop_opcode(e.op, unsigned, shr_u != 0)
format_into(s, "  %.{result} = {opcode}%.{left_reg}, %.{scaled_right}\n")
```

   A port simplifies the logic as well as the text. Each case is decided once, in one
   place (`docs/STANDARD.md` S-MATCH-3, `docs/REVIEW.md` A11). The rule has three parts:
   - **No dead arms.** A case handled by an earlier `return` has no arm in a later
     table. `emit_expr_binary` returns early for `And`/`Or`, so `int_binop_opcode`
     lists them with the operators that can't reach it.
   - **No repeated guards.** Test a shared condition once and nest the checks.
   - **No catch-all output.** A table from an enum to IR text lists every variant.
     The variants with no output return `no_name()`, and the caller reports a
     located error. A `_` is fine only when it means "none of these" (`false`,
     `None`, `pass`).

```text
# before: `And` can't get here, and an operator the table forgets is an add
OpKind.And | OpKind.BitAnd => "and i64 "
...
_ => "add i64 "
if (e.op == OpKind.Eq or e.op == OpKind.Ne) and refuse_pointer_strlit_eq(s, e)
    return 0
if (e.op == OpKind.Eq or e.op == OpKind.Ne) and refuse_tagged_enum_eq(s, e)
    return 0

# after: each case once; an unexpected operator is an error
OpKind.Add => "add i64 "
OpKind.BitAnd => "and i64 "
...
OpKind.Unset | OpKind.And | OpKind.Or | OpKind.Neg | ... => no_name()
if e.op == OpKind.Eq or e.op == OpKind.Ne
    if refuse_pointer_strlit_eq(s, e) or refuse_tagged_enum_eq(s, e) or ...
        return 0
```

4. Yes/no is a `bool`; a status plus an out-parameter is an `Option` (or a struct);
   a refusal reason is an `enum` with a text `match` (`Trap` in `emitter_expr_arith`).
5. A struct type behind `getelementptr %` is opened with `gep_struct_open` (the
   packed-struct check lives in `emit_name`); any other IR name is `ir_name(n)`.
6. Behaviour is the contract: `make ritz1-bootstrap` builds the compiler, and
   `tools/ritz1_ir_identity.py --ref <reference ritz1> --cand build/ritz1_bootstrap` (and the
   `ritz1` pair) compares the `.ll` of every module of ritz0/test,
   ritzlib and ritz1/src.  The reference is built from the commit before the port.
   A port that is not meant to change the IR changes none of it.

## Build

`ritz1/Makefile`. Each `src/*.ritz` compiles to its own `build/*.ll`
(ritz0, `--no-runtime`) and `build/*.o` (clang `-O2`). ritzlib objects come
from the shared artifact store (`cas.py get-or-build`). `ld` links them with
`runtime/ritz_start.x86_64.o`; no libc. `mkdeps.py` writes each module's
transitive imports to `build/*.d`, so a struct change rebuilds every
importer. `make bootstrap` repeats the build with `build/ritz1_bootstrap` as the
compiler to produce `build/ritz1`.

## Known structural debt

Tracked under AGAST #1812 (M1.3). `make arch-report` shows its shape.

- **No semantic phase yet** — types are inferred during emission and most
  checks still run inside the emitter. Sema exists; the move is #1816.
- **The emitter import cycle** is gone (AGAST #4697): #1818 took
  `emitter_core`, the typing (`emitter_types`) and the checks out of it,
  and #4697 broke the last seven modules' cycle with one dispatch seam
  (`emitter_seam`, the emit table). `CYCLE_BASELINE` in
  `tools/ritz1_arch.py` is empty, so the gate refuses any new cycle.
  Dissolving `emitter_core` and splitting the long functions the report
  lists is #1818's remainder.
- **Raw IR text** — the emitter writes IR as string fragments and re-parses
  its own output in post-passes (the packed-align and frame-limit scans). A
  typed IR builder is #1817.
- **Duplicated type tables** — several type→LLVM/size/sign ladders; one
  `TypeRef` and one table is #1889.
- **C idioms** — `i32` flags for bool, `*u8`+length for names, kind codes
  as ints. #1820.
- **Grammar** — special-cased assignment forms and parser shape; #1819.
