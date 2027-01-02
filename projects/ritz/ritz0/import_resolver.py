"""
Import Resolver for ritz0

Handles import statements by resolving import paths to files,
parsing them, and merging their definitions into the main module.

Import resolution order:
  1. Same directory as importing file: foo.ritz, foo/bar.ritz
  2. Project root (detected via .git or ritzlib/): ritzlib/sys.ritz
  3. RITZ_PATH environment variable (colon-separated directories)

Duplicate handling:
  - Structs: Error if same name with different definition
  - Functions: Error if same name with different signature
  - Constants: Error if same name with different value
  - Imported items are marked to avoid re-processing

Metadata caching:
  - .ritz-meta files store module exports for fast lookup
  - Cache invalidated based on source file timestamps
  - Allows incremental compilation without re-parsing unchanged files
"""

from pathlib import Path, PurePath
from typing import Set, Dict, Iterable, Optional, List
import copy
import os
import sys
import ritz_ast as rast
import module_interface
from binder_names import private_name, rename_fn_uses, uses_fn
from metadata import MetadataCache, extract_metadata, ModuleMetadata
from emitter.fn_cache import read_current_sig, source_file_hash, check_source_hash

# projects/ritz/resolve.py owns reading a package's `sources`.
# Appended, not prepended, as test_runner._build_module does: projects/ritz
# modules must not shadow PyPI packages of the same name.
_RITZ_DIR = str(Path(__file__).resolve().parent.parent)
if _RITZ_DIR not in sys.path:
    sys.path.append(_RITZ_DIR)
from resolve import package_sources  # noqa: E402
from parser import enum_from_name  # noqa: E402
from trait_bounds import COMPILER_TRAITS  # noqa: E402
from builtin_types import declares_builtin  # noqa: E402
from decl_names import names_in  # noqa: E402


_CACHED_SPAN = rast.Span("<cached>", 0, 0, 0)


def target_key(item) -> tuple:
    """The (os, arch) pair a gated item is restricted to.

    An item may carry `[[target_os]]`, `[[target_arch]]`, both, or neither
    (LANGUAGE_SPEC §17.2, AGAST #4117).  Only items with the same pair can be
    variants of one name; `(None, None)` is ungated.
    """
    if not hasattr(item, 'get_attr_value'):
        return (None, None)
    return (item.get_attr_value('target_os'), item.get_attr_value('target_arch'))


def targets_overlap(a: tuple, b: tuple) -> bool:
    """Is there a target both gates `a` and `b` (target_key pairs) admit:
    each of os and arch ungated on one side or the same on both?"""
    return all(x is None or y is None or x == y for x, y in zip(a, b))


def _always_together(a: list[rast.Item], b: list[rast.Item]) -> bool:
    """Do two files' definitions of one name always meet: one of each gated
    alike (both ungated included), or not both structs?  Else they are
    struct variants that meet on some targets only, which
    resolve_struct_variants judges after target filtering."""
    if not all(isinstance(x, rast.StructDef) for x in a + b):
        return True
    return any(target_key(x) == target_key(y) for x in a for y in b)


def file_digest(path: str) -> str:
    """The 8 hex digits a twin type's internal name carries (AGAST #4609):
    sha256 of symbol_file_key, as a private fn's symbol (AGAST #1858).  Only
    unique within one compile; ritz1 spells its own (type_twins.ritz)."""
    import hashlib
    # module_interface's, not emitter_llvmlite's: list_deps.py runs this
    # where llvmlite is absent (the builder image).
    return hashlib.sha256(module_interface.symbol_file_key(path).encode()).hexdigest()[:8]


def _rename_uses(node, name: str, new: str, seen: Set[int]) -> None:
    """Every use of the type `name` under `node` names `new` (AGAST #4609):
    a NamedType, a struct literal's or pattern's name, a variant pattern's
    qualifier, and an `Ident` (the `T` of `T.V`, `T.m()`, `T.from(v)`).  A
    local can't be named like a type in a file that uses the type."""
    if id(node) in seen:
        return
    seen.add(id(node))
    if isinstance(node, (list, tuple)):
        for child in node:
            _rename_uses(child, name, new, seen)
        return
    if isinstance(node, dict):
        for child in node.values():
            _rename_uses(child, name, new, seen)
        return
    if not hasattr(node, '__dataclass_fields__'):
        return
    if isinstance(node, (rast.NamedType, rast.Ident, rast.StructLit, rast.StructPattern)):
        if node.name == name and not getattr(node, 'slice_sugar', False):
            node.name = new
    if isinstance(node, (rast.StructLit, rast.VariantPattern)) and node.qualifier == name:
        node.qualifier = new
    for attr in node.__dataclass_fields__:
        if attr == 'span':
            continue
        child = getattr(node, attr, None)
        if child is None or isinstance(child, (str, int, float, bool)):
            continue
        _rename_uses(child, name, new, seen)


def _shape(node):
    """`node` without its spans and source file: what two declarations that
    say the same have in common."""
    if isinstance(node, (list, tuple)):
        return tuple(_shape(child) for child in node)
    if isinstance(node, dict):
        return tuple(sorted((str(k), _shape(v)) for k, v in node.items()))
    if not hasattr(node, '__dataclass_fields__'):
        return node if isinstance(node, (str, int, float, bool, type(None))) else repr(node)
    return (type(node).__name__,) + tuple(
        (attr, _shape(getattr(node, attr, None))) for attr in node.__dataclass_fields__
        if attr not in ('span', 'type_span', 'is_pub', 'doc', 'attrs'))


def _layout_attrs(item) -> List[tuple]:
    """The attributes of a type that say something of the type itself
    (`[[packed]]`), not where it exists."""
    return [(a.name, a.value) for a in getattr(item, 'attrs', None) or ()
            if a.name not in ('target_os', 'target_arch')]


def _same_type_text(a, b) -> bool:
    """Do two types, or parts of them, say the same, wherever they are
    written?  `*mut T` is another spelling of `*T` (LARB R74)."""
    if type(a) is not type(b):
        return False
    if isinstance(a, (list, tuple)):
        return len(a) == len(b) and all(map(_same_type_text, a, b))
    if not hasattr(a, '__dataclass_fields__'):
        return a == b
    if isinstance(a, rast.PtrType):
        return _same_type_text(a.inner, b.inner)
    return all(_same_type_text(getattr(a, name), getattr(b, name))
               for name, f in a.__dataclass_fields__.items() if f.compare and name != 'span')


def _rename_trait_uses(node, name: str, new: str, seen: Set[int]) -> None:
    """Every use of the trait `name` under `node` names `new`: an impl's
    trait, and a bound (`T: name`) of a fn, a method, a type or an impl."""
    if id(node) in seen:
        return
    seen.add(id(node))
    if isinstance(node, (list, tuple)):
        for child in node:
            _rename_trait_uses(child, name, new, seen)
        return
    if not hasattr(node, '__dataclass_fields__'):
        return
    if isinstance(node, rast.ImplBlock) and node.trait_name == name:
        node.trait_name = new
    for attr in ('type_param_bounds',):
        bounds = getattr(node, attr, None)
        if isinstance(bounds, dict):
            for param, traits in bounds.items():
                bounds[param] = [rast.BoundName(new, getattr(t, 'span', None), getattr(t, 'args', None))
                                 if str(t) == name else t for t in traits]
    if isinstance(node, rast.TypeParam):
        node.bounds = [new if b == name else b for b in node.bounds]
    for attr in node.__dataclass_fields__:
        if attr == 'span':
            continue
        child = getattr(node, attr, None)
        if child is None or isinstance(child, (str, int, float, bool, dict)):
            continue
        _rename_trait_uses(child, name, new, seen)


def _rename_const_uses(node, renamed: Dict[str, str], seen: Set[int]) -> None:
    """Every use of a renamed const under `node` names its new form
    (AGAST #5478): an `Ident` in a value, a const initializer or a type's
    array length, and an `IdentPattern`, which names a const when it is a
    match arm's constant pattern.  A file cannot name a local after one of
    its consts, so a match is the const."""
    if id(node) in seen:
        return
    seen.add(id(node))
    if isinstance(node, (list, tuple)):
        for child in node:
            _rename_const_uses(child, renamed, seen)
        return
    if isinstance(node, dict):
        for child in node.values():
            _rename_const_uses(child, renamed, seen)
        return
    if not hasattr(node, '__dataclass_fields__'):
        return
    if isinstance(node, (rast.Ident, rast.IdentPattern)):
        new = renamed.get(node.name)
        if new is not None:
            node.name = new
    for attr in node.__dataclass_fields__:
        if attr == 'span':
            continue
        child = getattr(node, attr, None)
        if child is None or isinstance(child, (str, int, float, bool)):
            continue
        _rename_const_uses(child, renamed, seen)


# The carriers' constructors that take a payload (LANGUAGE_SPEC §10).
CARRIER_PAYLOAD_CTORS = ('Some', 'Ok', 'Err')
CARRIER_NAMES = CARRIER_PAYLOAD_CTORS + ('None',)


def _qualified(node, owner: Dict[str, str], unit: Set[str]):
    """`node` written qualified, if it is a bare variant `owner` names an
    enum for: `V` -> `E.V`, `V(x)` -> `E.V(x)`; else None.  `unit` holds the
    owned names whose variant is a unit one: such a carrier name called with
    a payload, `Ok(())`, is Option's / Result's constructor, which every file
    sees, so it stays bare for its slot to decide (AGAST #4945).  A carrier
    name written qualified is marked `bare_carrier`: in its carrier's slot
    it is still the carrier's."""
    if isinstance(node, rast.Ident) and node.name in owner:
        return rast.Field(node.span, rast.Ident(node.span, owner[node.name]),
                          node.name, name_span=node.span,
                          bare_carrier=node.name in CARRIER_NAMES)
    if (isinstance(node, rast.Call) and isinstance(node.func, rast.Ident)
            and node.func.name in owner and not node.type_args
            and not (node.args and node.func.name in unit
                     and node.func.name in CARRIER_PAYLOAD_CTORS)):
        return rast.MethodCall(node.span, rast.Ident(node.span, owner[node.func.name]),
                               node.func.name, node.args, name_span=node.func.span,
                               bare_carrier=node.func.name in CARRIER_NAMES)
    return None


def _qualify_variants(node, owner: Dict[str, str], unit: Set[str], types: Set[str],
                      seen: Set[int]) -> None:
    """Write every bare variant under `node` that `owner` names an enum for
    qualified (import_resolver._qualify_seen_variants).  Patterns are not
    entered: a bare arm resolves against its scrutinee.  Nor is a bare
    receiver that names one of `types`: `Value.from_bool()` and `Kind.Text`
    name the type, a variant `Value` or `Kind` being reached as a receiver
    only qualified (AGAST #3618)."""
    if id(node) in seen or isinstance(node, rast.Pattern):
        return
    seen.add(id(node))
    if isinstance(node, list):
        for i, child in enumerate(node):
            new = _qualified(child, owner, unit)
            if new is not None:
                node[i] = child = new
            _qualify_variants(child, owner, unit, types, seen)
        return
    if isinstance(node, tuple):
        for child in node:
            _qualify_variants(child, owner, unit, types, seen)
        return
    if not hasattr(node, '__dataclass_fields__'):
        return
    for attr in node.__dataclass_fields__:
        if attr == 'span':
            continue
        # A call's callee name is no value: `Ok` of a bare `Ok(())` that
        # _qualified left for its slot is not `Ev.Ok` called with `()`.
        if attr == 'func' and isinstance(node, rast.Call) and isinstance(node.func, rast.Ident):
            continue
        child = getattr(node, attr, None)
        if child is None or isinstance(child, (str, int, float, bool)):
            continue
        if (attr == 'expr' and isinstance(node, (rast.MethodCall, rast.Field))
                and isinstance(child, rast.Ident) and child.name in types):
            continue
        new = _qualified(child, owner, unit)
        if new is not None:
            setattr(node, attr, new)
            child = new
        _qualify_variants(child, owner, unit, types, seen)


def parse_type_string(type_str: str) -> rast.Type:
    """Parse a type string back to a Type AST node."""
    if type_str is None or type_str == "void":
        return None
    if type_str.startswith('*'):
        # Pointer type
        mutable = False
        inner_str = type_str[1:]
        if inner_str.startswith('mut '):
            mutable = True
            inner_str = inner_str[4:]
        return rast.PtrType(_CACHED_SPAN, parse_type_string(inner_str), mutable)
    if type_str.startswith('&'):
        # Reference type
        mutable = False
        inner_str = type_str[1:]
        if inner_str.startswith('mut '):
            mutable = True
            inner_str = inner_str[4:]
        return rast.RefType(_CACHED_SPAN, parse_type_string(inner_str), mutable)
    if type_str.startswith('[') and ']' in type_str:
        # Array or slice type
        bracket_end = type_str.index(']')
        size_str = type_str[1:bracket_end]
        inner_str = type_str[bracket_end + 1:]
        if size_str == '':
            # Slice type: []T — sugar for `Span<T>` (see make_slice_type).
            # Metadata written before the desugaring landed still spells
            # slices this way, so keep reading it.
            return rast.make_slice_type(_CACHED_SPAN, parse_type_string(inner_str))
        else:
            # Array type: [N]T
            return rast.ArrayType(_CACHED_SPAN, int(size_str), parse_type_string(inner_str))
    if type_str.startswith('fn('):
        # Function type: fn(params) -> ret
        # Parse to proper FnType AST node
        try:
            # Find the matching closing paren for params
            depth = 0
            params_end = -1
            for i, c in enumerate(type_str):
                if c == '(':
                    depth += 1
                elif c == ')':
                    depth -= 1
                    if depth == 0:
                        params_end = i
                        break

            if params_end == -1:
                # Malformed, fall back to NamedType
                return rast.NamedType(_CACHED_SPAN, type_str, [])

            # Extract params and return type
            params_str = type_str[3:params_end]  # Skip 'fn('
            remainder = type_str[params_end + 1:].strip()

            # Parse params (simple split, doesn't handle nested fn types perfectly)
            param_types = []
            if params_str.strip():
                # Split by comma, but be careful with nested types
                parts = []
                current = ""
                depth = 0
                for c in params_str:
                    if c == '(' or c == '<':
                        depth += 1
                    elif c == ')' or c == '>':
                        depth -= 1
                    if c == ',' and depth == 0:
                        parts.append(current.strip())
                        current = ""
                    else:
                        current += c
                if current.strip():
                    parts.append(current.strip())
                param_types = [parse_type_string(p) for p in parts]

            # Parse return type (after ' -> ')
            ret_type = None
            if remainder.startswith('-> '):
                ret_str = remainder[3:].strip()
                if ret_str and ret_str != 'void':
                    ret_type = parse_type_string(ret_str)

            return rast.FnType(_CACHED_SPAN, param_types, ret_type)
        except Exception:
            # On any parse error, fall back to NamedType
            return rast.NamedType(_CACHED_SPAN, type_str, [])
    if '<' in type_str and type_str.endswith('>'):
        # Generic type: Name<Args>
        bracket_pos = type_str.index('<')
        name = type_str[:bracket_pos]
        args_str = type_str[bracket_pos + 1:-1]
        # Simple split by comma (doesn't handle nested generics perfectly)
        args = [parse_type_string(a.strip()) for a in args_str.split(',') if a.strip()]
        return rast.NamedType(_CACHED_SPAN, name, args)
    # Simple named type
    return rast.NamedType(_CACHED_SPAN, type_str, [])

class ImportError(Exception):
    """Error during import resolution: `file:line:column: message` when the
    construct it names has a place (`span`, in `file`), as ritz1 reports it."""

    def __init__(self, message: str, file: Optional[str] = None,
                 span: Optional[rast.Span] = None):
        self.message = message
        if file and span is not None and span.line > 0:
            super().__init__(f"{file}:{span.line}:{span.column}: {message}")
        else:
            super().__init__(message)


def keeps_name(item: rast.Item) -> bool:
    """Is the link symbol of `item`, a fn or `var`, its bare name: a `pub`
    one's, or an `[[export]]` one's (LANGUAGE_SPEC §17.9)?"""
    return item.is_pub or item.has_attr("export")


def _export_conflict(earlier: rast.Item, later: rast.Item) -> ImportError:
    """Two `[[export]]` definitions of one name, not both fns."""
    if earlier.source_file == later.source_file:
        where = f"defined twice, first at line {earlier.span.line}"
    else:
        where = f"defined in both {earlier.source_file} and {later.source_file}"
    return ImportError(f"Conflicting exported definition for '{later.name}': {where}",
                       later.source_file, later.span)


def _fn_conflict(name: str, earlier: rast.Item, later: rast.Item) -> ImportError:
    """Two definitions of fn `name`, located at the later one."""
    if earlier.source_file == later.source_file:
        where = f"defined twice, first at line {earlier.span.line}"
    else:
        where = f"defined in both {earlier.source_file} and {later.source_file}"
    return ImportError(f"Conflicting function definition for '{name}': {where}",
                       later.source_file, later.span)


# ============================================================================
# Export Map Types - Track public items exported by modules
# ============================================================================

class ExportEntry:
    """Represents a single exported item from a module."""

    def __init__(
        self,
        name: str,
        kind: str,  # "fn", "struct", "enum", "const", "var", "type_alias", "trait", "extern_fn"
        module_path: str,
        is_pub: bool = True,
        is_reexport: bool = False,
        original_module: Optional[str] = None
    ):
        self.name = name
        self.kind = kind
        self.module_path = module_path
        self.is_pub = is_pub
        self.is_reexport = is_reexport
        self.original_module = original_module or module_path

    def __repr__(self):
        return f"ExportEntry({self.name!r}, kind={self.kind!r}, pub={self.is_pub})"


class ModuleExports:
    """Collection of exports from a single module."""

    def __init__(self, module_path: str):
        self.module_path = module_path
        self.exports: Dict[str, ExportEntry] = {}

    def add_export(self, entry: ExportEntry):
        """Add an export entry."""
        self.exports[entry.name] = entry

    def has_export(self, name: str) -> bool:
        """Check if an export exists."""
        return name in self.exports

    def get_export(self, name: str) -> Optional[ExportEntry]:
        """Get an export entry by name."""
        return self.exports.get(name)

    def __repr__(self):
        return f"ModuleExports({self.module_path!r}, {len(self.exports)} exports)"


class DependencyMapping:
    """Represents a dependency namespace mapping for import resolution.

    Per RFC #109 §2.6:
    - import squeeze.gzip → squeeze/src/gzip.ritz (if squeeze is a dependency)
    """

    def __init__(self, name: str, path: Path, sources: List[str]):
        self.name = name          # Dependency name (used as import namespace)
        self.path = path          # Path to dependency root
        self.sources = sources    # Source directories within dependency

    def resolve_import(self, module_parts: List[str],
                       misses: Optional[Set[str]] = None) -> Optional[str]:
        """Resolve an import path within this dependency.

        Args:
            module_parts: Path parts after the dependency name
                         e.g., for "squeeze.gzip", this would be ["gzip"]
            misses: If given, every candidate probed and found missing is
                    added to it (AGAST #2030: the fast path's negative deps)

        Returns:
            Path to the .ritz file if found, None otherwise
        """
        if not module_parts:
            return None

        # Convert module path to file path: gzip → gzip.ritz
        file_rel = "/".join(module_parts[:-1] + [module_parts[-1] + ".ritz"]) if module_parts else ""

        # Search in dependency's source directories
        for src_dir in self.sources:
            candidate = self.path / src_dir / file_rel
            if candidate.exists():
                return str(candidate.resolve())
            if misses is not None:
                misses.add(os.path.abspath(str(candidate)))

        return None


class ImportResolver:
    """Resolves and processes import statements."""

    def __init__(
        self,
        project_root: Optional[str] = None,
        use_cache: bool = True,
        dependencies: Optional[Dict[str, DependencyMapping]] = None,
        source_roots: Optional[List[str]] = None,
        use_interfaces: bool = False,
    ):
        # G9: load imported modules as their interfaces
        # (module_interface.py) -- non-generic fn bodies stripped, cached in
        # the artifact store -- instead of lexing and parsing their sources.
        self.use_interfaces = use_interfaces
        # Track which files have been processed to avoid cycles
        self.processed_files: Set[str] = set()
        # Track which files are currently being processed (for cycle detection)
        self.processing_stack: List[str] = []
        # Collected items from all imports
        # Lists, as for functions: a name may have one variant per
        # [[target_os]]. Which one exists is decided after
        # target_os filtering (resolve_struct_variants).
        self.structs: Dict[str, List[rast.StructDef]] = {}
        self.enums: Dict[str, rast.EnumDef] = {}
        # Functions stored as lists to support multiple definitions with different
        # [[target_os]] attributes. The correct one is selected after target_os filtering.
        self.functions: Dict[str, List[rast.FnDef]] = {}
        self.extern_fns: Dict[str, rast.ExternFn] = {}
        # Constants stored as lists to support multiple definitions with different
        # [[target_os]] attributes. The correct one is selected after target_os filtering.
        self.constants: Dict[str, List[rast.ConstDef]] = {}
        self.variables: Dict[str, rast.VarDef] = {}
        self.type_aliases: Dict[str, rast.TypeAlias] = {}
        self.traits: Dict[str, rast.TraitDef] = {}
        # (LANGUAGE_SPEC §15.3) a struct, enum or type alias of a name
        # another file has registered.  Whether the two are one definition,
        # and whether two conflict, turns on what each file sees, so
        # _settle_type_twins decides once the closure is known.
        # `_type_copies` is, by the type's name in the merged module, every
        # file whose identical repeat of it was dropped.
        self._type_twins: Dict[str, List[rast.Item]] = {}
        self._type_copies: Dict[str, Set[str]] = {}
        # The compiled file's own private consts, which keep their names.
        self._own_private_consts: Set[str] = set()
        # The same for a trait (§15.3): one of a name already registered,
        # differing, from another file; _settle_trait_twins decides.
        self._trait_twins: Dict[str, List[rast.TraitDef]] = {}
        # Impl blocks indexed by (trait_name or None, type_name)
        self.impls: List[rast.ImplBlock] = []
        # Static assertions (not exported, but kept for const eval)
        self.static_asserts: List[rast.StaticAssert] = []
        # Project root for absolute imports (e.g., ritzlib.sys)
        self.project_root: Optional[Path] = Path(project_root).resolve() if project_root else None
        # Additional import paths from RITZ_PATH environment variable
        self.import_paths: List[Path] = []
        # Every RITZ_PATH entry, existing or not, in order: an entry created
        # after a compile is a place an import can newly resolve to, so its
        # candidates are probed (and recorded as misses) too.
        self._ritz_path_roots: List[Path] = []
        ritz_path = os.environ.get('RITZ_PATH', '')
        if ritz_path:
            for p in ritz_path.split(':'):
                if p:
                    self._ritz_path_roots.append(Path(p).resolve())
                if p and Path(p).exists():
                    self.import_paths.append(Path(p).resolve())
        # Every candidate path _resolve_import_path probed and found missing
        # before a hit.  The source-level fast path records these in the sig
        # (`import_misses`) and requires them to still be missing: resolution
        # is first match, so a new file at one changes what an import
        # resolves to while every import hash still matches.
        self.missed_candidates: Set[str] = set()
        # Every ritz.toml that shaped resolution of an imported namespace
        # (it registered the namespace, or was read on the way).  The fast
        # path hashes these with the imports: editing `sources` changes what
        # `<name>.*` resolves to.  Ones probed and absent go in
        # missed_candidates.
        self.config_files: set[str] = set()
        self._namespaces_recorded: set[str] = set()
        # Namespaces the caller passed in: they are in the compile mode key
        # and win over any ritz.toml, so no toml can change them.
        self._explicit_dependencies: set[str] = set(dependencies or {})
        # Metadata cache for incremental compilation
        self.use_cache = use_cache
        self.metadata_cache = MetadataCache() if use_cache else None
        # Track generated metadata for saving
        self.generated_metadata: Dict[str, ModuleMetadata] = {}
        # Export map: module_path -> ModuleExports
        self.module_exports: Dict[str, ModuleExports] = {}
        # Import aliases: from_file -> {alias -> module_path}
        self.import_aliases: Dict[str, Dict[str, str]] = {}
        # Every module this resolver loaded, by resolved path: what R54's
        # selective-import check reads (selective_import.py).
        self.loaded_modules: Dict[str, rast.Module] = {}
        # The file `resolve` compiles and its imports (_imports_of), and
        # _sees' memo of what each module defines.
        self._main_source: Optional[str] = None
        self._main_imports: List[rast.Import] = []
        self._definitions = None
        # Dependency mappings for namespace resolution
        self.dependencies: Dict[str, DependencyMapping] = dependencies.copy() if dependencies else {}
        # Auto-detect dependencies from RITZ_PATH entries with ritz.toml
        self._auto_detect_dependencies_from_ritz_path()
        # Source roots: directories to search for imports (e.g., ["src", "kernel/src"])
        # These are searched after relative imports but before project root
        self.source_roots: List[Path] = []
        # As _ritz_path_roots: every source root, existing or not.
        self._source_root_candidates: List[Path] = []
        if source_roots:
            for sr in source_roots:
                sr_path = Path(sr)
                if not sr_path.is_absolute() and self.project_root:
                    sr_path = self.project_root / sr_path
                self._source_root_candidates.append(sr_path.resolve())
                if sr_path.exists():
                    self.source_roots.append(sr_path.resolve())
        # _home_source_roots' answer depends only on the importing file's
        # directory; dependencies are fixed after __init__.  The dependency
        # roots are resolved once here, not per import: this sits on every
        # compile's import path.
        self._home_roots_cache: Dict[str, List[Path]] = {}
        # _resolve_import_path's answers, keyed by the import's parts, the
        # importing file's directory and the project root (all it reads).
        # A hit has already recorded its misses and tomls.
        self._import_path_cache: Dict[tuple, Optional[str]] = {}
        # _import_targets' answers, keyed by the importing module's path.
        self._import_targets_of: dict[str, list[str]] = {}
        # Per dependency: the package root and its source roots.  The package
        # root is a resolution root too, for an import spelled with the
        # package's own directory (`import lib.wire` in dns, whose package
        # root holds `lib/`).  Without it the import fell through to RITZ_PATH,
        # where the top package's `lib/wire.ritz` shadowed the dependency's.
        self._dependency_roots: List[tuple[Path, List[Path]]] = []
        for dep in self.dependencies.values():
            dep_root = Path(dep.path).resolve()
            if self.project_root is not None and dep_root == self.project_root:
                continue
            source_roots: List[Path] = []
            for sr in dep.sources:
                if sr.startswith("!"):
                    continue
                source_roots.append((dep_root / sr).resolve())
            self._dependency_roots.append((dep_root, source_roots))

    def _auto_detect_dependencies_from_ritz_path(self):
        """Auto-detect dependencies from RITZ_PATH entries with ritz.toml.

        For each directory in RITZ_PATH that has a ritz.toml, parse it and
        add the project as a dependency namespace. This allows imports like
        'squeeze.gzip' to resolve correctly when squeeze is in RITZ_PATH.

        Also checks subdirectories of RITZ_PATH entries, so if RITZ_PATH
        contains '/path/to/projects', we'll find '/path/to/projects/ritzunit'.
        """
        try:
            import tomllib
        except ImportError:
            try:
                import tomli as tomllib
            except ImportError:
                return  # Can't parse TOML, skip auto-detection

        def register_project(project_path: Path):
            """Register a project from its path if it has ritz.toml."""
            dep_name = project_path.name
            if dep_name in self.dependencies:
                return

            toml_path = project_path / "ritz.toml"
            if not toml_path.exists():
                return

            try:
                with open(toml_path, "rb") as f:
                    config = tomllib.load(f)

                sources = package_sources(config, ["src"])

                # Register as a dependency
                self.dependencies[dep_name] = DependencyMapping(
                    name=dep_name,
                    path=project_path,
                    sources=sources
                )
            except Exception:
                pass  # Skip on any error

        for import_path in self.import_paths:
            # First try the import_path itself
            register_project(import_path)

            # Also check subdirectories (for workspace-style RITZ_PATH entries)
            # This handles the case where RITZ_PATH contains '/path/to/projects'
            # and we want to find '/path/to/projects/ritzunit', etc.
            if import_path.is_dir():
                for subdir in import_path.iterdir():
                    if subdir.is_dir():
                        register_project(subdir)

    # ============================================================================
    # Export Map Building
    # ============================================================================

    def _build_export_map(self, module: rast.Module, module_path: str) -> ModuleExports:
        """Build an export map for a module, tracking public items."""
        exports = ModuleExports(module_path)

        for item in module.items:
            # Skip imports and impl blocks - they don't export at module level
            if isinstance(item, rast.Import):
                continue
            if isinstance(item, rast.ImplBlock):
                continue

            # Check if item has is_pub attribute and it's True
            is_pub = getattr(item, 'is_pub', False)
            if not is_pub:
                continue

            # Determine kind and name
            if isinstance(item, rast.FnDef):
                kind = "fn"
                name = item.name
            elif isinstance(item, rast.ExternFn):
                kind = "extern_fn"
                name = item.name
            elif isinstance(item, rast.StructDef):
                kind = "struct"
                name = item.name
            elif isinstance(item, rast.EnumDef):
                kind = "enum"
                name = item.name
            elif isinstance(item, rast.ConstDef):
                kind = "const"
                name = item.name
            elif isinstance(item, rast.VarDef):
                kind = "var"
                name = item.name
            elif isinstance(item, rast.TypeAlias):
                kind = "type_alias"
                name = item.name
            elif isinstance(item, rast.TraitDef):
                kind = "trait"
                name = item.name
            else:
                continue

            entry = ExportEntry(
                name=name,
                kind=kind,
                module_path=module_path,
                is_pub=True
            )
            exports.add_export(entry)

        return exports

    def _validate_selective_import(
        self,
        import_node: rast.Import,
        exports: ModuleExports
    ) -> Dict[str, ExportEntry]:
        """Validate a selective import and return matched exports.

        Args:
            import_node: The import AST node
            exports: The module's export map

        Returns:
            Dict mapping item names to their export entries

        Raises:
            ImportError if a requested item is not exported
        """
        result = {}

        # If import has specific items, validate each one
        items = getattr(import_node, 'items', None)
        if items:
            for item_name in items:
                entry = exports.get_export(item_name)
                if entry is None:
                    raise ImportError(
                        f"'{item_name}' is not exported by module "
                        f"'{'.'.join(import_node.path)}'"
                    )
                result[item_name] = entry
        else:
            # Non-selective import - return all exports
            result = dict(exports.exports)

        return result

    def _register_import_alias(self, alias: str, module_path: str, from_file: str):
        """Register an import alias for qualified name resolution.

        Args:
            alias: The alias name (e.g., 'sys' for 'import ritzlib.sys')
            module_path: Full path to the imported module
            from_file: The file that contains the import
        """
        if from_file not in self.import_aliases:
            self.import_aliases[from_file] = {}
        self.import_aliases[from_file][alias] = module_path

    def resolve_qualified_name(
        self,
        qualifier: str,
        name: str,
        from_file: str
    ) -> Optional[ExportEntry]:
        """Resolve a qualified name (e.g., sys::prints).

        Args:
            qualifier: The module alias (e.g., 'sys')
            name: The item name (e.g., 'prints')
            from_file: The file context

        Returns:
            ExportEntry if found, None otherwise
        """
        # Get the module path for the alias
        aliases = self.import_aliases.get(from_file, {})
        module_path = aliases.get(qualifier)
        if module_path is None:
            return None

        # Get exports for that module
        exports = self.module_exports.get(module_path)
        if exports is None:
            return None

        return exports.get_export(name)

    def _process_re_exports(
        self,
        module: rast.Module,
        module_path: str,
        module_exports: ModuleExports
    ):
        """Process pub import statements and add re-exported items.

        Args:
            module: The module containing potential pub import statements
            module_path: Path to the module
            module_exports: The ModuleExports to add re-exports to
        """
        for item in module.items:
            if not isinstance(item, rast.Import):
                continue

            # Check if this is a pub import (re-export)
            is_pub = getattr(item, 'is_pub', False)
            if not is_pub:
                continue

            # Get exports from the imported module
            imported_module_path = self._resolve_import_path(item.path, module_path)
            if imported_module_path is None or imported_module_path not in self.module_exports:
                # If we haven't built the export map yet, skip for now
                # This will be handled in a second pass
                continue

            imported_exports = self.module_exports[imported_module_path]

            # Validate and get the items to re-export
            re_exported_items = self._validate_selective_import(item, imported_exports)

            # Add each re-exported item to our module's exports
            for item_name, entry in re_exported_items.items():
                # Create a new entry that marks this as a re-export
                re_export_entry = ExportEntry(
                    name=entry.name,
                    kind=entry.kind,
                    module_path=module_path,
                    is_pub=True,
                    is_reexport=True,
                    original_module=entry.original_module
                )
                module_exports.add_export(re_export_entry)

    # ============================================================================
    # Import Resolution
    # ============================================================================

    def resolve(self, module: rast.Module, source_path: str,
                closure_only: bool = False) -> rast.Module:
        """Resolve all imports in a module and return merged module.

        Args:
            module: The parsed module with potential Import nodes
            source_path: Path to the source file (for resolving relative imports)
            closure_only: Only the closure (processed_files, missed_candidates,
                config_files) is wanted: the passes that only rewrite the
                merged items, and can refuse nothing, are skipped

        Returns:
            New module with all imported items merged in
        """
        source_path = str(Path(source_path).resolve())
        self.processed_files.add(source_path)

        # Auto-detect project root if not provided
        if self.project_root is None:
            self.project_root = self._find_project_root(Path(source_path).parent)

        # Process imports first
        imports = [item for item in module.items if isinstance(item, rast.Import)]
        non_imports = [item for item in module.items if not isinstance(item, rast.Import)]

        self._main_source = source_path
        self._main_imports = imports
        for imp in imports:
            self._process_import(imp, source_path)

        # Collect items from this module
        for item in non_imports:
            self._register_item(item, source_path)
        self._settle_type_twins(source_path, rename=not closure_only)
        self._settle_trait_twins(source_path, rename=not closure_only)
        if not closure_only:
            self._qualify_seen_variants()
            self._keep_one_fn(source_path)

        # Build merged module
        merged_items = []

        # Add all collected items in order: structs, enums, type_aliases, traits, constants, variables, extern_fns, impls, functions
        for struct_list in self.structs.values():
            merged_items.extend(struct_list)
        merged_items.extend(self.enums.values())
        merged_items.extend(self.type_aliases.values())
        merged_items.extend(self.traits.values())
        # Flatten constant lists (multiple constants with same name may exist
        # due to [[target_os]] attributes - filtering happens later)
        for const_list in self.constants.values():
            merged_items.extend(const_list)
        merged_items.extend(self.variables.values())
        merged_items.extend(self.extern_fns.values())
        merged_items.extend(self.impls)
        # Flatten function lists (multiple functions with same name may exist
        # due to [[target_os]] attributes - filtering happens later)
        for fn_list in self.functions.values():
            merged_items.extend(fn_list)
        merged_items.extend(self.static_asserts)

        result = rast.Module(module.span, merged_items)

        # `alias::item` is left as a QualifiedIdent: `::` was removed in RERITZ
        # (LANGUAGE_SPEC §15.3), and the emitter refuses every one with its
        # location; it is never rewritten to `item`.

        # Extract and cache metadata for the main module
        # IMPORTANT: Extract from original `module` (has Import nodes) not `result` (merged)
        if self.use_cache:
            meta = extract_metadata(module, source_path)
            self.generated_metadata[source_path] = meta
            self.metadata_cache.put(meta)

        return result

    def _process_import(self, imp: rast.Import, from_file: str):
        """Process a single import statement."""
        import_path = self._resolve_import_path(imp.path, from_file)

        if import_path is None:
            raise ImportError(f"Cannot find module: {'.'.join(imp.path)}", from_file, imp.span)

        # Register import alias if present (Issue #99: qualified import support)
        # e.g., import ritzlib.sys as sys -> register 'sys' alias for from_file
        if imp.alias:
            self._register_import_alias(imp.alias, import_path, from_file)

        # Skip if already processed
        if import_path in self.processed_files:
            return

        # Check for cycles
        if import_path in self.processing_stack:
            cycle = ' -> '.join(self.processing_stack + [import_path])
            raise ImportError(f"Circular import detected: {cycle}")

        # Mark as being processed
        self.processing_stack.append(import_path)
        self.processed_files.add(import_path)

        try:
            # --- Incremental compilation: .ritz.sig-based import caching ---
            # Before re-parsing, check if a .ritz.sig exists for this module
            # with a matching source hash. If so, use cached metadata instead
            # of re-lexing/re-parsing. This eliminates re-parsing all 34+
            # ritzlib modules on every compilation.
            sig_data = read_current_sig(import_path)
            if sig_data is not None:
                try:
                    import_source = Path(import_path).read_text()
                    current_hash = source_file_hash(import_source)
                    cached_hash = sig_data.get('source_hash')
                    if current_hash == cached_hash:
                        # Source unchanged — try metadata cache or parse once
                        # The sig file confirms the source hasn't changed,
                        # so we can trust in-memory metadata cache if available
                        if self.use_cache and self.metadata_cache:
                            cached_meta = self.metadata_cache.get(import_path)
                            if cached_meta is not None:
                                has_generics = any(fn.is_generic for fn in cached_meta.functions)
                                has_generics = has_generics or any(s.is_generic for s in cached_meta.structs)
                                has_generics = has_generics or any(len(i.type_params) > 0 for i in cached_meta.impls)
                                if not has_generics:
                                    self._register_items_from_metadata(cached_meta, import_path)
                                    for nested_import_path in cached_meta.imports:
                                        nested_imp = rast.Import(rast.Span("<cached>", 0, 0, 0), nested_import_path.split('.'))
                                        self._process_import(nested_imp, import_path)
                                    return
                except OSError:
                    pass  # Fall through to full parse

            # Try to use cached metadata first (faster incremental compilation)
            if self.use_cache and self.metadata_cache:
                cached_meta = self.metadata_cache.get(import_path)
                if cached_meta is not None:
                    # Skip cache if module has generic functions, structs, or impls
                    # We need the actual bodies for monomorphization
                    has_generics = any(fn.is_generic for fn in cached_meta.functions)
                    has_generics = has_generics or any(s.is_generic for s in cached_meta.structs)
                    has_generics = has_generics or any(len(i.type_params) > 0 for i in cached_meta.impls)
                    if not has_generics:
                        # Use cached metadata - convert to AST items without reparsing
                        self._register_items_from_metadata(cached_meta, import_path)
                        # Recursively process cached imports
                        for nested_import_path in cached_meta.imports:
                            nested_imp = rast.Import(rast.Span("<cached>", 0, 0, 0), nested_import_path.split('.'))
                            self._process_import(nested_imp, import_path)
                        return

            # Cache miss or disabled - load the module's interface, or read
            # and parse the imported file
            if self.use_interfaces:
                imported_module = module_interface.load_interface(import_path)
            else:
                source = Path(import_path).read_text()
                imported_module = module_interface.parse_source(source, import_path)
            self.loaded_modules[import_path] = imported_module

            # Extract and cache metadata for this imported module, before its
            # private consts are renamed, so a `.ritz-meta` keeps the names
            # its file wrote.
            if self.use_cache:
                meta = extract_metadata(imported_module, import_path)
                self.generated_metadata[import_path] = meta
                self.metadata_cache.put(meta)

            # A private const stays with its own file's generic bodies but
            # never joins this compile's namespace.
            self._mangle_private_consts(imported_module, import_path)

            # Process imports in the imported module
            for item in imported_module.items:
                if isinstance(item, rast.Import):
                    self._process_import(item, import_path)
                else:
                    self._register_item(item, import_path)

        finally:
            self.processing_stack.pop()

    def load_module(self, import_path: str) -> rast.Module:
        """The module at a resolved import path, as `_process_import`
        loads it (its interface, or a full parse), loaded at most once."""
        module = self.loaded_modules.get(import_path)
        if module is None:
            if self.use_interfaces:
                module = module_interface.load_interface(import_path)
            else:
                module = module_interface.parse_source(
                    Path(import_path).read_text(), import_path)
            self.loaded_modules[import_path] = module
        return module

    def _find_project_root(self, start_dir: Path) -> Optional[Path]:
        """Walk up from start_dir looking for project root indicators.

        Project root is detected by presence of:
          - .git directory (most reliable)
          - ritzlib/ directory (indicates project with standard library)

        Note: We don't use ritz.toml because packages within a project
        each have their own ritz.toml, and we want the workspace root.
        """
        current = start_dir.resolve()
        while current != current.parent:
            if (current / '.git').exists():
                return current
            if (current / 'ritzlib').is_dir():
                return current
            current = current.parent
        return None

    def _record_namespace_tomls(self, name: str) -> None:
        """Record the ritz.toml files that decide whether `name` is a
        dependency namespace, and with which `sources` (AGAST #2087).

        _auto_detect_dependencies_from_ritz_path registers `name` from the
        first of, per RITZ_PATH entry in order, `<entry>/ritz.toml` (when the
        entry is itself named `name`) and `<entry>/<name>/ritz.toml`.  Each
        candidate up to the one that registered `name` is recorded: present
        ones in config_files (hashed), absent ones in missed_candidates.
        Entries that do not exist yet are probed too, as in #2030.
        """
        if name in self._namespaces_recorded or name in self._explicit_dependencies:
            return
        self._namespaces_recorded.add(name)
        winner = self.dependencies.get(name)
        for root in self._ritz_path_roots:
            pkg_dirs = [root] if root.name == name else []
            pkg_dirs.append(root / name)
            for pkg_dir in pkg_dirs:
                toml = os.path.abspath(str(pkg_dir / "ritz.toml"))
                if not os.path.exists(toml):
                    self.missed_candidates.add(toml)
                    continue
                self.config_files.add(toml)
                # A toml that failed to parse registered nothing: the next
                # candidate still could.
                if winner is not None and winner.path == pkg_dir:
                    return

    def _home_source_roots(self, from_file: str) -> List[Path]:
        """The dependency `from_file` belongs to: its package root, then the
        source root containing the file.

        A bare import inside a dependency names a module of that package:
        angelo's `import types` means angelo/src/types.ritz wherever angelo
        is compiled from. Without this, such an import fell through to the
        top package's roots, so prism had to list ../angelo/src among its own
        `sources` — and then a bare `import types` in prism bound angelo's
        font types instead of prism's own (AGAST #3572).

        The package root comes first for an import spelled with the package's
        directory: a dependency laid out as `lib/` (dns, cryptosec) writes
        `import lib.wire`, which names `<package>/lib/wire.ritz`.  Resolving
        it from the source root would probe `<package>/lib/lib/wire.ritz`
        and fall through to RITZ_PATH, where another package's `lib/wire.ritz`
        shadows it.

        Only dependencies get this treatment: this package's own precedence
        is its `sources` order, unchanged. The most specific containing source
        root wins; negated `sources` entries (`!foo`) match nothing.
        """
        key = os.path.dirname(from_file)
        cached = self._home_roots_cache.get(key)
        if cached is not None:
            return cached
        if not self._dependency_roots:
            return []
        p = Path(from_file).resolve()
        chosen: Optional[Path] = None
        chosen_root: Optional[Path] = None
        for dep_root, roots in self._dependency_roots:
            try:
                p.relative_to(dep_root)
            except ValueError:
                continue
            for root in roots:
                try:
                    p.relative_to(root)
                except ValueError:
                    continue
                if chosen_root is None or len(root.parts) > len(chosen_root.parts):
                    chosen_root = root
                    chosen = dep_root
            if chosen_root is None and (chosen is None or len(dep_root.parts) > len(chosen.parts)):
                chosen = dep_root
        answer: List[Path] = []
        if chosen is not None:
            answer.append(chosen)
        if chosen_root is not None and chosen_root != chosen:
            answer.append(chosen_root)
        self._home_roots_cache[key] = answer
        return answer

    def _resolve_import_path(self, path_parts: List[str], from_file: str) -> Optional[str]:
        """Resolve an import path to an actual file path.

        Resolution order:
        1. Relative to importing file: foo.ritz, foo/bar.ritz
        2. The importing file's dependency's source roots
        3. This package's source roots (e.g., ["src", "kernel/src"])
        4. From project root: ritzlib/sys.ritz
        5. From RITZ_PATH directories

        Answered once per (import, importing directory): the closure passes
        ask the same again for every file of the closure.
        """
        key = (tuple(path_parts), os.path.dirname(from_file), self.project_root)
        if key in self._import_path_cache:
            return self._import_path_cache[key]
        found = self._probe_import_path(path_parts, from_file)
        self._import_path_cache[key] = found
        return found

    def _probe_import_path(self, path_parts: List[str], from_file: str) -> Optional[str]:
        """_resolve_import_path's search, uncached: probes the filesystem."""
        base_dir = Path(from_file).parent

        if path_parts:
            self._record_namespace_tomls(path_parts[0])

        # Check if first part is a dependency namespace
        # e.g., "squeeze.gzip" → check if "squeeze" is a dependency
        if len(path_parts) >= 1 and path_parts[0] in self.dependencies:
            dep = self.dependencies[path_parts[0]]
            # If not found in dependency, don't fall through to other resolution
            # This prevents accidental shadowing of dependency names
            return dep.resolve_import(path_parts[1:], self.missed_candidates)

        relative_path = Path(*path_parts[:-1]) / f"{path_parts[-1]}.ritz" if len(path_parts) > 1 else Path(f"{path_parts[0]}.ritz")
        flat_name = '.'.join(path_parts) + '.ritz'

        # Each root is tried as foo/bar.ritz, then foo.bar.ritz:
        #   1. the importing file's directory
        #   2. the importing file's dependency's source roots
        #   3. this package's source roots (e.g., ["src", "kernel/src"])
        #   4. the project root
        #   5. RITZ_PATH entries
        # Roots that do not exist are still tried: their candidates miss, and
        # are recorded as such, so creating the root later invalidates.
        roots: List[Path] = [base_dir]
        roots.extend(self._home_source_roots(from_file))
        roots.extend(self._source_root_candidates)
        if self.project_root:
            roots.append(self.project_root)
        roots.extend(self._ritz_path_roots)

        for root in roots:
            for candidate in (root / relative_path, root / flat_name):
                if candidate.exists():
                    return str(candidate.resolve())
                # A miss BEFORE the hit: a file appearing here later would
                # win, so the fast path must see it.
                self.missed_candidates.add(os.path.abspath(str(candidate)))

        return None

    def direct_imports(self, source_path: str) -> List[str]:
        """Resolved paths of the modules `source_path` imports directly.

        Parses the file with the real lexer/parser, so every import form
        counts: `import a.b`, `import a.b { X }`, `pub import a.b`,
        `import a.b as y`, multi-line brace lists. Resolution goes through
        `_resolve_import_path`, the same code the compiler uses, with this
        resolver's project root, source roots and dependency namespaces.

        AGAST #1832: the build cache (`cache.py`) builds its per-module
        import graph from this. It used to run its own regex, which matched
        only the bare form and missed 30% of imports.

        Unresolvable imports are skipped. Compiling the file reports them.

        Returns:
            Absolute paths in source order, without duplicates.
        """
        source_path = str(Path(source_path).resolve())
        if self.project_root is None:
            # Same auto-detection `resolve()` does for the main file.
            self.project_root = self._find_project_root(Path(source_path).parent)
        # The interface keeps every import, and is the entry the compiler
        # loads next (G9).
        if module_interface.enabled():
            module = module_interface.load_interface(source_path)
        else:
            source = Path(source_path).read_text()
            module = module_interface.parse_source(source, source_path)
        found: List[str] = []
        for item in module.items:
            if not isinstance(item, rast.Import):
                continue
            resolved = self._resolve_import_path(item.path, source_path)
            if resolved is not None and resolved not in found:
                found.append(resolved)
        return found

    def _register_items_from_metadata(self, meta: ModuleMetadata, source_file: str):
        """Register AST items from cached metadata (avoids re-parsing).

        Creates minimal AST nodes from metadata. For functions, we create FnDef
        nodes with empty bodies (suitable for generating `declare` statements
        in separate compilation mode).
        """
        from metadata import FnSignature, StructMeta, EnumMeta, ConstMeta, TypeAliasMeta, TraitMeta

        dummy_span = rast.Span("<cached>", 0, 0, 0)


        # Register functions
        for fn_sig in meta.functions:
            params = [
                rast.Param(
                    span=dummy_span,
                    name=p['name'],
                    type=parse_type_string(p['type'])
                )
                for p in fn_sig.params
            ]

            if fn_sig.is_extern:
                # ExternFn - just a declaration
                extern_fn = rast.ExternFn(
                    span=dummy_span,
                    name=fn_sig.name,
                    params=params,
                    ret_type=parse_type_string(fn_sig.ret_type),
                    varargs=False
                )
                extern_fn.source_file = source_file
                if fn_sig.name not in self.extern_fns:
                    self.extern_fns[fn_sig.name] = extern_fn
            else:
                # FnDef with empty body (for declarations in separate compilation)
                # The body=Block([]) makes this suitable for `declare` emission
                fn_def = rast.FnDef(
                    span=dummy_span,
                    name=fn_sig.name,
                    params=params,
                    ret_type=parse_type_string(fn_sig.ret_type),
                    body=rast.Block(dummy_span, [], None),  # Empty body - import only needs signature
                    is_extern=False,
                    type_params=fn_sig.type_params if fn_sig.is_generic else None,
                    is_pub=fn_sig.is_pub
                )
                fn_def.source_file = source_file
                if fn_sig.name not in self.functions:
                    self.functions[fn_sig.name] = [fn_def]
                else:
                    self.functions[fn_sig.name].append(fn_def)

        # Register structs
        for struct_meta in meta.structs:
            fields = [
                (f['name'], parse_type_string(f['type']))
                for f in struct_meta.fields
            ]
            struct_def = rast.StructDef(
                span=dummy_span,
                name=struct_meta.name,
                fields=fields,
                type_params=struct_meta.type_params if struct_meta.is_generic else None,
                decl_key=struct_meta.decl_key
            )
            struct_def.source_file = source_file
            if struct_meta.name not in self.structs:
                self.structs[struct_meta.name] = [struct_def]

        # Register enums
        for enum_meta in meta.enums:
            variants = []
            for v in enum_meta.variants:
                variant_fields = [parse_type_string(f) for f in v['fields']]
                # Absent for bare/tuple variants and for metadata written
                # before struct variants existed.
                variants.append(rast.Variant(dummy_span, v['name'], variant_fields,
                                             field_names=list(v.get('field_names', [])),
                                             discriminant=v.get('discriminant')))
            enum_def = rast.EnumDef(
                span=dummy_span,
                name=enum_meta.name,
                variants=variants,
                type_params=enum_meta.type_params or [],
                decl_key=enum_meta.decl_key
            )
            enum_def.source_file = source_file
            if enum_meta.name not in self.enums:
                self.enums[enum_meta.name] = enum_def

        # Register constants
        for const_meta in meta.constants:
            # Use actual value from metadata (required for compile-time resolution)
            # Handle array vs scalar values
            if isinstance(const_meta.value, list):
                # Array constant - create ArrayLit
                elements = [rast.IntLit(dummy_span, v) for v in const_meta.value]
                value_ast = rast.ArrayLit(dummy_span, elements)
            else:
                # Scalar constant - create IntLit
                value_ast = rast.IntLit(dummy_span, const_meta.value)
            const_def = rast.ConstDef(
                span=dummy_span,
                name=const_meta.name,
                type=parse_type_string(const_meta.type),
                value=value_ast,
                is_pub=getattr(const_meta, 'is_pub', True)
            )
            const_def.source_file = source_file
            # A metadata import has no generic bodies to keep, so its
            # private consts need only the legacy visible view.
            if const_def.is_pub:
                self._register_const_definition(const_def)
            else:
                self._add_private_const_view(const_def, const_def.name)

        # Register type aliases
        for alias_meta in meta.type_aliases:
            type_alias = rast.TypeAlias(
                span=dummy_span,
                name=alias_meta.name,
                target=parse_type_string(alias_meta.target),
                decl_key=alias_meta.decl_key
            )
            type_alias.source_file = source_file
            if alias_meta.name not in self.type_aliases:
                self.type_aliases[alias_meta.name] = type_alias

        # Register traits
        for trait_meta in meta.traits:
            methods = []
            for m in trait_meta.methods:
                params = [
                    rast.Param(span=dummy_span, name=p['name'], type=parse_type_string(p['type']))
                    for p in m['params']
                ]
                method = rast.FnDef(
                    span=dummy_span,
                    name=m['name'],
                    params=params,
                    ret_type=parse_type_string(m['ret_type']),
                    body=rast.Block(dummy_span, [], None),
                    is_extern=False,
                    type_params=None
                )
                methods.append(method)
            trait_def = rast.TraitDef(
                span=dummy_span,
                name=trait_meta.name,
                methods=methods,
                type_params=list(trait_meta.type_params)
            )
            trait_def.source_file = source_file
            if trait_meta.name not in self.traits:
                self.traits[trait_meta.name] = trait_def

        # Register impl blocks
        from metadata import ImplMeta
        for impl_meta in meta.impls:
            methods = []
            for m in impl_meta.methods:
                params = [
                    rast.Param(span=dummy_span, name=p['name'], type=parse_type_string(p['type']))
                    for p in m['params']
                ]
                method = rast.FnDef(
                    span=dummy_span,
                    name=m['name'],
                    params=params,
                    ret_type=parse_type_string(m['ret_type']),
                    body=rast.Block(dummy_span, [], None),
                    is_extern=False,
                    type_params=None,
                    is_pub=m.get('is_pub', True)
                )
                method.source_file = source_file
                methods.append(method)
            impl_block = rast.ImplBlock(
                span=dummy_span,
                trait_name=impl_meta.trait_name,
                type_name=impl_meta.type_name,
                methods=methods,
                type_params=impl_meta.type_params if impl_meta.type_params else [],
                impl_type=parse_type_string(impl_meta.impl_type) if impl_meta.impl_type else None,
                trait_args=[parse_type_string(a) for a in impl_meta.trait_args]
            )
            impl_block.source_file = source_file
            self.impls.append(impl_block)

    def _import_targets(self, path: str) -> list[str]:
        """The files the imports of the module at `path` resolve to, in
        import order, unresolvable ones left out; resolved once per module,
        as the closure passes ask each file again for every type and fn."""
        targets = self._import_targets_of.get(path)
        if targets is None:
            found = (self._resolve_import_path(imp.path, path) for imp in self._imports_of(path))
            targets = [t for t in found if t is not None]
            self._import_targets_of[path] = targets
        return targets

    def _imports_of(self, path: str) -> List[rast.Import]:
        """The import declarations of the module at `path`."""
        if path == self._main_source:
            return self._main_imports
        return [i for i in self.load_module(path).items
                if isinstance(i, rast.Import)]

    def _sees(self, path: str, fn: rast.FnDef) -> bool:
        """Is `fn` (a `pub` fn) in the namespace of the module at `path`: does
        one of its imports bring it in, directly or by `pub import`?"""
        from selective_import import _Definitions
        if self._definitions is None:
            self._definitions = _Definitions(self)
        for target in self._import_targets(path):
            entry = self._definitions.defined(target).get(fn.name)
            if (entry is not None and entry[1] == fn.source_file
                    and getattr(entry[0], 'is_pub', False)):
                return True
        return False

    def _mangle_private_consts(self, module: rast.Module,
                               source_file: str) -> None:
        """Give each private const of an imported module a name unique to its
        file, and rewrite its uses there (AGAST #5478).

        A private const is visible only in its own file (LANGUAGE_SPEC
        §15.2), yet the importer instantiates that file's generic and async
        bodies in its own object, and those must still reach the const.  A
        per-file name keeps it reachable from its own bodies while leaving
        the importer's namespace alone: the original name never enters it,
        and another file's private const of the same name cannot clash."""
        private = [item.name for item in module.items
                   if isinstance(item, rast.ConstDef) and not item.is_pub]
        if not private:
            return
        digest = file_digest(source_file)
        renamed = {name: private_name(digest, name) for name in private}
        for item in module.items:
            if isinstance(item, rast.ConstDef) and item.name in renamed:
                original = item.name
                item.name = renamed[original]
                # R54 still counts the const under the name its file wrote.
                item.original_name = original
            _rename_const_uses(item, renamed, set())

    def _is_main_file(self, source_file: str) -> bool:
        """True when `source_file` is the file this compile is building.

        A private item belongs to its own file's namespace (LANGUAGE_SPEC
        §15.3), so only the compiled file's private items are merged in."""
        return self._main_source is not None and (
            os.path.realpath(source_file) == self._main_source)

    @staticmethod
    def _check_export(item: rast.Item, earlier: Optional[rast.Item]) -> None:
        """Refuse `[[export]] item` beside `earlier`, a registered
        `[[export]]` definition of its name of another kind, or a second `var`."""
        if (earlier is not None and earlier.has_attr("export") and item.has_attr("export")):
            raise _export_conflict(earlier, item)

    def _fns_coexist(self, a: rast.FnDef, b: rast.FnDef) -> bool:
        """Can two fns of one name both exist on one target (AGAST #1858)?

        A private fn is in its own file's namespace only (LANGUAGE_SPEC
        §15.3), so it clashes with a fn of its own file, and with a `pub` fn
        its file imports. Two `pub` fns always clash: each is in the
        namespace of every file that imports it, and both are external
        symbols of one name.  So do two whose symbol is the name for any
        reason (keeps_name).
        """
        if a.source_file == b.source_file:
            return False
        if keeps_name(a) and keeps_name(b):
            return False
        if not a.is_pub and not b.is_pub:
            return True
        private, public = (a, b) if b.is_pub else (b, a)
        return not self._sees(private.source_file, public)

    def _keep_one_fn(self, source_path: str) -> None:
        """Of the fns of one name _fns_coexist let through, keep those the
        file being compiled sees: its own, or else the `pub` ones.  A file's
        fns of a name are its target variants of one fn (an ungated one is
        the variant for every target), so they are kept or dropped together.

        A merged module has one flat namespace, so a private fn that must
        stay beside the kept one moves to a name unique to its file, with
        its file's uses rewritten (_rename_private_fn):

        - the compiled file's own private fn, when another file has a `pub`
          or `[[export]]` one it coexists with (AGAST #5627).  That one keeps the name,
          because imported generic bodies emitted here call it by it
          (§15.1); otherwise the private fn captured an imported generic's
          call (session's `start` shadowed transport's).
        - another file's private fn that a generic of its file names, since
          the instance emitted here must reach it, not the kept one (#1858).

        The other fns are other files' private fns, which this file can't
        call (§15.2) and whose objects define them (internal linkage); one
        is kept only for §15.2's error at a call.  Two `pub` fns never
        coexist: where both survive target filtering, resolve_fn_variants
        refuses them."""
        for name, fns in list(self.functions.items()):
            units: dict[str, list[rast.FnDef]] = {}
            for fn in fns:
                units.setdefault(fn.source_file, []).append(fn)
            if len(units) < 2:
                continue
            own = units.get(source_path, [])
            public = [fn for fn in fns if keeps_name(fn) and fn.source_file != source_path]
            private = [f for f, unit in units.items() if f != source_path
                       and not any(keeps_name(fn) for fn in unit)]
            moved = []
            if (own and public and not any(keeps_name(fn) for fn in own)
                    and all(self._fns_coexist(o, p) for o in own for p in public)):
                moved = [self._rename_private_fn(name, fn) for fn in own]
                own = []
            # Another file's private fns stay only where nothing else does.
            dropped = private if own or public else private[1:]
            for f in dropped:
                if self._generic_uses(f, name):
                    moved += [self._rename_private_fn(name, fn) for fn in units[f]]
            for renamed in moved:
                self.functions.setdefault(renamed.name, []).append(renamed)
            gone = {f for f in dropped} | ({source_path} if not own else set())
            self.functions[name] = [fn for fn in fns if fn.source_file not in gone]

    def _rename_private_fn(self, name: str, fn: rast.FnDef) -> rast.FnDef:
        """Name the private fn `name` after its file, and rewrite its uses in
        that file's bodies (AGAST #5627, #1858).

        It moves to `__priv_<file>_name`, as a private const does (#5478).
        A local may take a fn's name and wins (§4.3), so `rename_fn_uses`
        leaves a use a local shadows.  The item is copied so metadata, which
        is extracted from the parsed module, keeps the name the file wrote;
        `original_fn_name` keeps the symbol that name gives, the one the
        fn's own object defines and another object's instance calls."""
        renamed = copy.copy(fn)
        renamed.name = private_name(file_digest(fn.source_file), name)
        renamed.original_fn_name = name
        for item in self._file_items(fn.source_file):
            rename_fn_uses(item, name, renamed.name)
        return renamed

    def _file_items(self, source_path: str) -> Iterable[rast.Item]:
        """The items with bodies of the file at `source_path`: its fns and
        impl methods."""
        for fns in self.functions.values():
            for fn in fns:
                if getattr(fn, 'source_file', None) == source_path:
                    yield fn
        for block in self.impls:
            if getattr(block, 'source_file', None) != source_path:
                continue
            for method in block.methods:
                yield method

    def _generic_uses(self, path: str, name: str) -> bool:
        """Does a body of the module at `path` that this compile reads name
        its file's fn `name`, to call it or as a value: a generic fn or
        generic impl method, whose instance is emitted here, or an async fn
        or method, whose future is laid out here from what it awaits
        (§16.1)?"""
        if path == self._main_source:
            return False  # its own instances are emitted with its own fns
        module = self.loaded_modules.get(path)
        if module is None:
            return False  # registered from metadata: no generics (see above)
        for item in module.items:
            if isinstance(item, rast.FnDef) and (item.type_params or item.is_async):
                templates = [item]
            elif isinstance(item, rast.ImplBlock) and item.type_params:
                templates = item.methods
            elif isinstance(item, rast.ImplBlock):
                templates = [m for m in item.methods if m.is_async]
            else:
                continue
            if any(uses_fn(fn, name) for fn in templates):
                return True
        return False

    def _twin_of(self, item: rast.Item, existing: List[rast.Item],
                 source_file: str) -> bool:
        """Hold `item` aside, and say so, when another file has registered a
        type of its name (`existing`, the same kind), or it is a held enum's
        generated `E.from`.  Whether the two are one definition or conflict is
        the closure's question (_settle_type_twins), not registration
        order's."""
        held = self._type_twins.get(item.name, [])
        if isinstance(item, rast.FnDef):
            for enums in self._type_twins.values():
                for twin in enums:
                    if (isinstance(twin, rast.EnumDef) and twin.source_file == source_file
                            and enum_from_name(twin.name) == item.name):
                        twin.from_fn = item
                        return True
            return False
        if any(h.source_file == source_file for h in held):
            self._type_twins[item.name].append(item)  # another variant of it
            return True
        for other in existing:
            if other.source_file == source_file:
                continue
            if (isinstance(item, rast.StructDef)
                    and not targets_overlap(target_key(other), target_key(item))):
                continue
            self._type_twins.setdefault(item.name, []).append(item)
            return True
        return False

    def _same_text(self, a: List[rast.Item], b: List[rast.Item]) -> bool:
        """Do two files' definitions of one name (a struct's target variants)
        say the same wherever they meet?"""
        meet = [(x, y) for x in a for y in b
                if targets_overlap(target_key(x), target_key(y))]
        equal = {rast.StructDef: self._structs_equal, rast.EnumDef: self._enums_equal,
                 rast.TypeAlias: self._type_aliases_equal}
        return bool(meet) and all(
            type(x) is type(y) and equal[type(x)](x, y)
            and _layout_attrs(x) == _layout_attrs(y) for x, y in meet)

    def _one_definition_groups(self, held: Dict[str, Dict[str, List[rast.Item]]]
                               ) -> Dict[str, List[List[str]]]:
        """`held` is each held type name's declaring files and what each
        declares.  The files of each name, grouped by definition, in order:
        two are one definition when both are `pub`, say the same, and every
        name they say means one definition in both files (§15.3).  A private
        type is its own file's however alike another file's is.

        Types name each other in cycles, so this starts from the text alone
        and splits a group while some name in it means two."""
        group: Dict[tuple, tuple] = {}   # (name, file) -> its group's first
        for name, by_file in held.items():
            for f, items in by_file.items():
                group[name, f] = (name, next(
                    (g for g in by_file if g == f or (
                        group.get((name, g)) == (name, g)
                        and all(i.is_pub for i in by_file[g] + items)
                        and self._same_text(by_file[g], items))), f))
        means = {(name, f): [self._means(f, said, held) for i in items for said in names_in(i)]
                 for name, by_file in held.items() for f, items in by_file.items()}
        while True:
            says = {k: (group[k], [group.get(m, m) for m in means[k]]) for k in group}
            split: Dict[tuple, tuple] = {}
            for name, by_file in held.items():
                for f in by_file:
                    split[name, f] = (name, next(
                        g for g in by_file if says[name, g] == says[name, f]))
            if split == group:
                break
            group = split
        groups: Dict[str, List[List[str]]] = {}
        for name, by_file in held.items():
            firsts: Dict[tuple, List[str]] = {}
            for f in by_file:
                firsts.setdefault(group[name, f], []).append(f)
            groups[name] = list(firsts.values())
        return groups

    def _means(self, path: str, name: str, held: Dict[str, Dict[str, List[rast.Item]]]):
        """What `name`, in the text of a type the file at `path` declares,
        means there: a key of `held`'s (name, file), or for a name that means
        one thing in every file, the name.  An imported private const has a
        name of its own already (_mangle_private_consts)."""
        if name in self._own_private_consts and self._is_main_file(path):
            return (name, path)
        files = held.get(name)
        if files is None:
            return name
        if path in files:
            return (name, path)
        for f in files:
            if self._type_sees(path, name, {f}):
                return (name, f)
        return (name, next((f for f in files if declares_builtin(name, f)), None))

    def _cross_kind_twin(self, item: rast.Item, source_file: str) -> bool:
        """AGAST #4914 (LANGUAGE_SPEC §15.3): a struct, enum or type alias
        conflicts with one of its name of a *different* kind too -- `pub
        enum Command` in one file beside `pub struct Command` in another --
        not only within its own kind.  Each kind used to register into its
        own dict (self.structs / self.enums / self.type_aliases) and never
        compared against the others, so both compilers built a program that
        imported one `Command` of each: the second import silently won
        wherever the two met.  Held aside as a twin like _twin_of's, so
        _settle_type_twins judges it by which file sees both."""
        other = None
        if not isinstance(item, rast.StructDef):
            variants = self.structs.get(item.name)
            if variants:
                other = variants[0]
        if other is None and not isinstance(item, rast.EnumDef):
            other = self.enums.get(item.name)
        if other is None and not isinstance(item, rast.TypeAlias):
            other = self.type_aliases.get(item.name)
        if other is None or other.source_file == source_file:
            return False
        self._type_twins.setdefault(item.name, []).append(item)
        return True

    def type_copies(self) -> Dict[str, Set[str]]:
        """Each type's name in the merged module to the files that declared an
        identical repeat of it, which was dropped (§15.3: one definition)."""
        return {name: set(files) for name, files in self._type_copies.items()}

    def _type_sees(self, path: str, name: str, files: Set[str]) -> bool:
        """Does the module at `path` see the type `name` that `files`
        declare (one definition, or identical repeats of it): declares it,
        or imports a module that defines it `pub` (§15.1), directly or by
        `pub import`?  A non-`pub` type is private to its file (AGAST #4963,
        §15.3), as a non-`pub` fn is: no importer sees it."""
        from selective_import import TYPE_DECLARATIONS, _Definitions, _is_pub
        if path in files:
            return True
        if self._definitions is None:
            self._definitions = _Definitions(self)
        for target in self._import_targets(path):
            entry = self._definitions.defined(target, TYPE_DECLARATIONS).get(name)
            if entry is not None and entry[1] in files and _is_pub(entry[0]):
                return True
        return False

    def _settle_type_twins(self, source_path: str, rename: bool = True) -> None:
        """Types follow the fn rule (AGAST #4609, LANGUAGE_SPEC §15.3): two
        definitions of one type name conflict only in a file that sees both.

        Every file of the closure is asked, as each is compiled on its own
        and an import's code is emitted here too (a generic's body).  Where
        none sees two, the definition this file sees keeps its name (a
        built-in's ritzlib declaration always does: builtin_types.
        declares_builtin); every other is renamed `Name__<file hash>` (_symbol_name's hash) in the
        items of the files that see it, so one merged module holds both.
        Its methods keep the original type name in their symbol
        (`symbol_type`), which its own object defines; the symbol also
        carries the defining file (AGAST #5484), so the two twins' methods
        of one name stay two symbols.  Without `rename` (a closure query)
        conflicts are still refused, and nothing is renamed."""
        held: Dict[str, Dict[str, List[rast.Item]]] = {}
        for name, twins in self._type_twins.items():
            kept = self.structs.get(name) or [self.enums.get(name) or self.type_aliases.get(name)]
            for item in [k for k in kept if k is not None] + twins:
                held.setdefault(name, {}).setdefault(item.source_file, []).append(item)
        # Before any is renamed: it reads each type's text as written.
        for name, groups in self._one_definition_groups(held).items():
            self._settle_type_name(name, held[name], groups, source_path, rename)

    def _settle_type_name(self, name: str, by_file: Dict[str, List[rast.Item]],
                          groups: List[List[str]], source_path: str, rename: bool) -> None:
        """_settle_type_twins for one name: `by_file` is what each file
        declares, and each of `groups` the files of one definition."""
        # A file that sees two only gated apart leaves both standing:
        # resolve_struct_variants judges them on the compiled target.
        meet_by_target = False
        for path in sorted(self.processed_files) if len(groups) > 1 else ():
            seen = [f for f in (next((f for f in g if self._type_sees(path, name, {f})), None)
                                for g in groups) if f is not None]
            together = [(a, b) for i, a in enumerate(seen) for b in seen[i + 1:]
                        if _always_together(by_file[a], by_file[b])]
            if len(seen) >= 2 and not together:
                meet_by_target = True
            elif together:
                first, second = together[0]
                kind = {rast.StructDef: 'struct', rast.EnumDef: 'enum',
                        rast.TypeAlias: 'type alias'}[type(by_file[first][0])]
                where = '' if path in (first, second) else f"; {path} sees both"
                raise ImportError(
                    f"Conflicting {kind} definition for '{name}': "
                    f"defined in both {first} and {second}{where}")
        named = {g[0]: name for g in groups}
        if rename and not meet_by_target:
            # A built-in's ritzlib declaration (`struct Span<T>`) is the
            # type `[T]` and R36's concrete impls name in every file, so
            # it keeps its name even where its twin is the one seen.
            own = next((g for g in groups if any(declares_builtin(name, f) for f in g)), None)
            if own is None:
                own = next((g for g in groups if self._type_sees(source_path, name, set(g))), None)
            for g in groups:
                if g is not own:
                    named[g[0]] = f"{name}__{file_digest(g[0])}"
                    seers = {p for p in self.processed_files
                             if self._type_sees(p, name, set(g))}
                    self._rename_type(name, named[g[0]], seers)
        self.structs.pop(name, None)
        self.enums.pop(name, None)
        self.type_aliases.pop(name, None)
        del self._type_twins[name]
        for g in groups:
            # The first file's definition stands for each repeat of it, a
            # variant for a target the first doesn't declare for itself.
            standing: List[rast.Item] = []
            for f in g:
                fresh = [i for i in by_file[f] if f == g[0]
                         or target_key(i) not in {target_key(s) for s in standing}]
                standing.extend(fresh)
                if f != g[0]:
                    self._type_copies.setdefault(named[g[0]], set()).add(f)
            for item in standing:
                self._file_type(item)

    def _trait_sees(self, path: str, name: str, files: Set[str]) -> bool:
        """Is the trait `name` that `files` declare in the namespace of the
        module at `path`: declared there, or `pub` in a module it imports,
        directly or by `pub import`, whole or with `name` in the import's
        list (§15.1)?"""
        from selective_import import TRAIT_DECLARATIONS, _Definitions, _is_pub
        if path in files:
            return True
        if self._definitions is None:
            self._definitions = _Definitions(self)
        for imp in self._imports_of(path):
            target = self._resolve_import_path(imp.path, path)
            if target is None or (imp.items and name not in imp.items):
                continue
            entry = self._definitions.defined(target, TRAIT_DECLARATIONS).get(name)
            if entry is not None and entry[1] in files and _is_pub(entry[0]):
                return True
        return False

    def _settle_trait_twins(self, source_path: str, rename: bool = True) -> None:
        """Traits follow the fn rule too (LANGUAGE_SPEC §15.3): two traits of
        one name in different modules conflict only in a file that sees both,
        declared or imported.  Where none does, each `impl Trait for T` and
        each bound means the trait its own file sees: the one this file sees
        keeps its name, and every other is renamed `Name__<file hash>` in
        the items of the files that see it, so the merged module holds both
        and every later pass, which finds a trait by its name, finds the
        right one.  Without `rename` (a closure query) conflicts are still
        refused, and nothing is renamed."""
        for name, held in list(self._trait_twins.items()):
            by_file: Dict[str, rast.TraitDef] = {self.traits[name].source_file: self.traits[name]}
            for twin in held:
                by_file.setdefault(twin.source_file, twin)
            # Declarations that say the same are one trait, as a type's
            # identical repeats are.
            groups: List[Set[str]] = []
            for f, trait in by_file.items():
                same = next((g for g in groups
                             if _shape(by_file[next(iter(g))]) == _shape(trait)), None)
                if same is None:
                    groups.append({f})
                else:
                    same.add(f)
            for path in sorted(self.processed_files):
                seen = [g for g in groups if self._trait_sees(path, name, g)]
                if len(seen) >= 2:
                    first, second = sorted(min(g) for g in seen)[:2]
                    where = '' if any(path in g for g in seen) else f"; {path} sees both"
                    raise ImportError(
                        f"Conflicting trait definition for '{name}': "
                        f"defined in both {first} and {second}{where}")
            del self._trait_twins[name]
            if not rename:
                continue
            own = next((g for g in groups if self._trait_sees(source_path, name, g)), groups[0])
            self.traits[name] = by_file[min(own)]
            for group in groups:
                if group is own:
                    continue
                new = f"{name}__{file_digest(min(group))}"
                seers = {p for p in self.processed_files if self._trait_sees(p, name, group)}
                trait = by_file[min(group)]
                trait.written_name = name
                self.traits[new] = trait
                self._rename_trait(name, new, seers)

    def _rename_trait(self, name: str, new: str, files: Set[str]) -> None:
        """The trait `name` is `new` in every item declared by one of
        `files`: the declaration, an impl's trait and a bound."""
        seen: Set[int] = set()
        for item in self._all_items():
            if getattr(item, 'source_file', None) not in files:
                continue
            if isinstance(item, rast.TraitDef) and item.name == name:
                item.name = new
            _rename_trait_uses(item, name, new, seen)

    def _all_items(self) -> List[rast.Item]:
        """Every item registered so far, twins held aside included."""
        items: List[rast.Item] = []
        for group in (self.structs.values(), self.functions.values(),
                      self.constants.values()):
            for lst in group:
                items.extend(lst)
        items.extend(self.enums.values())
        items.extend(self.type_aliases.values())
        items.extend(self.traits.values())
        items.extend(self.variables.values())
        items.extend(self.extern_fns.values())
        items.extend(self.impls)
        items.extend(self.static_asserts)
        for twins in self._trait_twins.values():
            items.extend(twins)
        for held in self._type_twins.values():
            items.extend(held)
            items.extend(h.from_fn for h in held if getattr(h, 'from_fn', None) is not None)
        return items

    def _seen_enums(self, path: str) -> Set[str]:
        """The enums in the namespace of the module at `path`, by the names
        they have here: its own, and those its imports bring in: all a plain
        import's module defines, only what a selective import lists (§15.1)."""
        from selective_import import _Definitions
        if self._definitions is None:
            self._definitions = _Definitions(self)
        names = {e.name for e in self.enums.values() if e.source_file == path}
        for imp in self._imports_of(path):
            target = self._resolve_import_path(imp.path, path)
            if target is None:
                continue
            for name, (item, _) in self._definitions.defined(target).items():
                if isinstance(item, rast.EnumDef) and (not imp.items or name in imp.items):
                    names.add(item.name)
        return names

    def _qualify_seen_variants(self) -> None:
        """Bare-variant ambiguity is judged over the enums a file sees
        (AGAST #4609, LANGUAGE_SPEC §15.3).  The merged module holds every
        enum of the closure, and later passes judge a bare variant over all
        of them, so where some enum the file doesn't see also declares it,
        and exactly one it sees does, its bare uses in that file's items are
        written qualified: `V` is `E.V`, `V(x)` is `E.V(x)`.  A match arm's
        bare pattern resolves against the scrutinee, so it is left alone."""
        declarers: Dict[str, Set[str]] = {}
        units: Set[tuple] = set()   # (enum, variant) of each unit variant
        for enum in self.enums.values():
            if enum.type_params:
                continue
            for variant in enum.variants:
                declarers.setdefault(variant.name, set()).add(enum.name)
                if not variant.fields:
                    units.add((enum.name, variant.name))
        shared = {v: ds for v, ds in declarers.items() if len(ds) >= 2}
        if not shared:
            return
        types = set(self.structs) | set(self.enums)
        by_file: Dict[str, List[rast.Item]] = {}
        for item in self._all_items():
            by_file.setdefault(getattr(item, 'source_file', None), []).append(item)
        for path in sorted(self.processed_files):
            seen = self._seen_enums(path)
            owner = {}
            for v, ds in shared.items():
                mine = ds & seen
                if len(mine) == 1:
                    owner[v] = next(iter(mine))
            if owner:
                unit = {v for v, e in owner.items() if (e, v) in units}
                _qualify_variants(by_file.get(path, []), owner, unit, types, set())

    def _file_type(self, item: rast.Item) -> None:
        """Register a settled twin under the name it now has."""
        if isinstance(item, rast.StructDef):
            self.structs.setdefault(item.name, []).append(item)
        elif isinstance(item, rast.EnumDef):
            self.enums[item.name] = item
            from_fn = getattr(item, 'from_fn', None)
            if from_fn is not None:
                self.functions.setdefault(from_fn.name, []).append(from_fn)
        else:
            self.type_aliases[item.name] = item

    def _rename_type(self, name: str, new: str, files: Set[str]) -> None:
        """`name` is `new` in every item declared by one of `files`: the
        definition itself, its generated `E.from`, its impls, and every use
        (AGAST #4609).  A use is a type (`NamedType`), a struct literal or
        pattern, an impl's type, a `T.V` / `T.m()` qualifier or a pattern's.
        A method keeps `name` as the type part of its symbol
        (`symbol_type`), so its own object's definition is the one a caller
        reaches."""
        from_old, from_new = enum_from_name(name), enum_from_name(new)
        items = self._all_items()
        seen: Set[int] = set()
        for item in items:
            if getattr(item, 'source_file', None) not in files:
                continue
            if isinstance(item, (rast.StructDef, rast.EnumDef, rast.TypeAlias)) and item.name == name:
                item.name = new
            if isinstance(item, rast.ImplBlock) and item.type_name == name:
                item.type_name = new
                for method in item.methods:
                    method.symbol_type = name
            if (isinstance(item, rast.FnDef) and getattr(item, 'generated', False)
                    and item.name == from_old):
                item.name = from_new
                fns = self.functions.get(from_old, [])
                if item in fns:
                    fns.remove(item)
                    if not fns:
                        del self.functions[from_old]
                    self.functions.setdefault(from_new, []).append(item)
            _rename_uses(item, name, new, seen)

    def _register_item(self, item: rast.Item, source_file: str):
        """Register an item, checking for duplicates."""
        # Track which file this item came from (for separate compilation)
        item.source_file = source_file

        if isinstance(item, rast.StructDef):
            # LANGUAGE_SPEC §17.2: a [[target_os]] / [[target_arch]] struct
            # exists only on its target, so a name may have one variant per
            # target pair. Two that always coexist --
            # both ungated, or both gated to the same pair -- must be
            # identical (an identical repeat is dropped). A gated variant
            # beside an ungated one coexists only on its own target: another
            # file's is a twin (_twin_of), and where a file sees both,
            # resolve_struct_variants decides after target filtering.
            if self._cross_kind_twin(item, source_file):
                return
            item_target = target_key(item)
            variants = self.structs.setdefault(item.name, [])
            if self._twin_of(item, variants, source_file):
                return
            for existing in variants:
                if target_key(existing) != item_target:
                    continue
                if not self._structs_equal(existing, item):
                    raise ImportError(
                        f"Conflicting struct definition for '{item.name}': "
                        f"defined in both {existing.source_file} and {source_file}"
                    )
                return
            variants.append(item)

        elif isinstance(item, rast.FnDef):
            # One list per name: its target variants (LANGUAGE_SPEC §17.2;
            # target filtering selects one), and other files' fns of that
            # name.  Two gated alike, both ungated included, are both there
            # on every target that has either, so they must coexist by the
            # visibility rule (§15.3, _fns_coexist) whatever the target
            # being compiled: keeping two that don't would let filtering
            # silently pick one, and callers of the other run the wrong
            # body.  Bodies are not compared: an import is seen through its
            # interface.  _keep_one_fn picks the one this compile declares.
            fns = self.functions.setdefault(item.name, [])
            generated = getattr(item, 'generated', False)
            if generated and self._twin_of(item, [], source_file):
                return
            for existing in fns:
                if target_key(existing) != target_key(item):
                    continue
                # Two generated `E__from` fns left here come from one file's
                # identical enums, so the first is kept.
                if generated and getattr(existing, 'generated', False):
                    return
                if not self._fns_coexist(existing, item):
                    raise _fn_conflict(item.name, existing, item)
            self._check_export(item, self.variables.get(item.name))
            fns.append(item)

        elif isinstance(item, rast.ExternFn):
            if item.name in self.extern_fns:
                pass  # Duplicate extern declarations are OK
            else:
                self.extern_fns[item.name] = item

        elif isinstance(item, rast.ConstDef):
            aliased = getattr(item, 'original_name', None)
            if aliased is not None:
                # An imported private const arrives under a name unique to
                # its file (_mangle_private_consts), so it
                # never clashes.  Its file's generic bodies reach it there;
                # other files keep the legacy view of a uniquely named
                # private const (see _add_private_const_view).
                self._register_const_definition(item)
                self._add_private_const_view(item, aliased)
                return
            self._register_const_definition(item)

        elif isinstance(item, rast.VarDef):
            for earlier in [self.variables.get(item.name), *self.functions.get(item.name, [])]:
                self._check_export(item, earlier)
            if item.name in self.variables:
                raise ImportError(
                    f"Duplicate module-level variable '{item.name}': "
                    f"defined in both {source_file} and previous import"
                )
            else:
                self.variables[item.name] = item

        elif isinstance(item, rast.EnumDef):
            if self._cross_kind_twin(item, source_file):
                return
            if item.name in self.enums:
                existing = self.enums[item.name]
                # One file's identical repeat is dropped.
                repeat = existing.source_file == source_file and self._enums_equal(existing, item)
                if not repeat and not self._twin_of(item, [existing], source_file):
                    raise ImportError(
                        f"Conflicting enum definition for '{item.name}': "
                        f"defined in both {source_file} and previous import"
                    )
            else:
                self.enums[item.name] = item

        elif isinstance(item, rast.TypeAlias):
            if self._cross_kind_twin(item, source_file):
                return
            if item.name in self.type_aliases:
                existing = self.type_aliases[item.name]
                # One file's identical repeat is dropped.
                repeat = existing.source_file == source_file and self._type_aliases_equal(existing, item)
                if not repeat and not self._twin_of(item, [existing], source_file):
                    raise ImportError(
                        f"Conflicting type alias definition for '{item.name}': "
                        f"defined in both {source_file} and previous import"
                    )
            else:
                self.type_aliases[item.name] = item

        elif isinstance(item, rast.TraitDef):
            existing = self.traits.get(item.name)
            if (existing is not None and existing.source_file != source_file
                    and item.name not in COMPILER_TRAITS
                    and _shape(existing) != _shape(item)):
                # Another module's trait of this name: both stand unless
                # some file sees the two (_settle_trait_twins).
                self._trait_twins.setdefault(item.name, []).append(item)
            else:
                # A repeat of one declaration, or the compiler's own trait
                # spelled again: the last stands for all.
                self.traits[item.name] = item

        elif isinstance(item, rast.ImplBlock):
            # Impl blocks are collected into a list
            # Duplicates are allowed and merged by the emitter
            # Propagate source_file to methods for separate compilation
            for method in item.methods:
                method.source_file = source_file
            self.impls.append(item)

        elif isinstance(item, rast.StaticAssert):
            # Static asserts are collected for compile-time evaluation
            # Only keep asserts from the main module (not imports)
            self.static_asserts.append(item)

    def resolve_struct_variants(self, module: rast.Module) -> rast.Module:
        """After target_os filtering, at most one definition of each struct
        name may remain (AGAST #4054): drop identical repeats, and reject a
        differing pair (a gated variant beside an ungated one on its own
        target)."""
        kept: Dict[str, rast.StructDef] = {}
        items = []
        for item in module.items:
            if isinstance(item, rast.StructDef):
                first = kept.get(item.name)
                if first is not None:
                    if not self._structs_equal(first, item):
                        raise ImportError(
                            f"Conflicting struct definition for '{item.name}': "
                            f"defined in both {first.source_file} and {item.source_file}"
                        )
                    continue
                kept[item.name] = item
            items.append(item)
        return rast.Module(module.span, items)

    def resolve_fn_variants(self, module: rast.Module) -> rast.Module:
        """After target_os filtering, at most one definition of each fn name
        may remain (AGAST #4270, LANGUAGE_SPEC §15.3).

        Two gated alike that may not coexist are refused at registration,
        and _keep_one_fn reduces those that may to the ones this compile
        sees; what filtering can leave is two gated differently that meet on
        this target, such as a gated variant beside an ungated one.  That is
        a conflict, as for structs (#4054/#4111): bodies are not compared,
        since an import is seen through its interface."""
        kept: Dict[str, rast.FnDef] = {}
        for item in module.items:
            if isinstance(item, rast.FnDef):
                first = kept.get(item.name)
                if first is not None:
                    raise _fn_conflict(item.name, first, item)
                kept[item.name] = item
        return module

    def _structs_equal(self, a: rast.StructDef, b: rast.StructDef) -> bool:
        """Check if two struct definitions are equivalent."""
        if a.name != b.name:
            return False
        if a.type_params != b.type_params or len(a.fields) != len(b.fields):
            return False
        for (aname, atype), (bname, btype) in zip(a.fields, b.fields):
            if aname != bname:
                return False
            if not self._types_equal(atype, btype):
                return False
        return True

    def _enums_equal(self, a: rast.EnumDef, b: rast.EnumDef) -> bool:
        """Check if two enum definitions are equivalent."""
        if a.name != b.name:
            return False
        if a.type_params != b.type_params or len(a.variants) != len(b.variants):
            return False
        if not _same_type_text(a.repr, b.repr):
            return False
        for av, bv in zip(a.variants, b.variants):
            if av.name != bv.name or av.discriminant != bv.discriminant:
                return False
            # Compare variant fields
            if len(av.fields) != len(bv.fields):
                return False
            for af, bf in zip(av.fields, bv.fields):
                if not self._types_equal(af, bf):
                    return False
            # Field names are part of the variant's interface: two definitions
            # that differ only in field names are not interchangeable for
            # named construction or named patterns.
            if list(av.field_names) != list(bv.field_names):
                return False
        return True

    def _register_const_definition(self, item: rast.ConstDef) -> None:
        """Add a declared const under its own name.

        Constants with [[target_os]] / [[target_arch]] can have multiple
        definitions with the same name, one per target pair, so the name
        maps to a list.  A `pub` const takes the name from an imported
        private const's legacy view (AGAST #5478).  So does the compiled
        file's own const, for its target: the view is for other files, and
        the imported file's own bodies read its per-file name, so keeping
        both emitted two globals of one name.  A view for another target
        stays (fd.ritz's Harland-only O_NONBLOCK leaves sys's for Linux)."""
        own = self._is_main_file(getattr(item, 'source_file', '') or '')
        if own and not item.is_pub:
            self._own_private_consts.add(item.name)
        if item.is_pub or own:
            existing = self.constants.get(item.name)
            if existing is not None:
                existing[:] = [c for c in existing
                               if not getattr(c, 'is_private_view', False)
                               or (own and not item.is_pub
                                   and target_key(c) != target_key(item))]
                if not existing:
                    del self.constants[item.name]
        has_target = target_key(item) != (None, None)
        if item.name in self.constants:
            existing_list = self.constants[item.name]
            # Check if any existing constant conflicts (same target pair
            # or neither is gated)
            for existing in existing_list:
                if getattr(existing, 'is_private_view', False):
                    continue
                existing_has_target = target_key(existing) != (None, None)
                if has_target and existing_has_target:
                    # Both gated - OK if different pairs
                    if target_key(item) == target_key(existing):
                        if not self._consts_equal(existing, item):
                            raise ImportError(
                                f"Conflicting constant definition for '{item.name}': "
                                f"defined differently for same target_os"
                            )
                        # Same definition - skip adding duplicate
                        break
                elif not has_target and not existing_has_target:
                    # Neither is gated - must be identical
                    if not self._consts_equal(existing, item):
                        raise ImportError(
                            f"Conflicting constant definition for '{item.name}': "
                            f"defined differently in multiple files"
                        )
                    # Same definition - skip adding duplicate
                    break
                # else: one gated and one not - this is OK, both should be kept
            else:
                # No conflict found - add to list
                self.constants[item.name].append(item)
        else:
            self.constants[item.name] = [item]

    def _add_private_const_view(self, item: rast.ConstDef, name: str) -> None:
        """Let a uniquely named private const keep its old visible name.

        LANGUAGE_SPEC §15.3 notes that const privacy is not enforced, and
        packages rely on it (`fs` reads `sys`'s `O_WRONLY`); the imported
        const's own file reads the per-file name.  A `pub` const of the name
        wins (the view is not added, or is dropped when the `pub` arrives),
        and a second file's private const of the name is ambiguous: the
        first view stays, and the later const is reachable only from its own
        file, so no two private consts ever clash (AGAST #5478)."""
        existing = self.constants.get(name)
        if existing is not None:
            key = target_key(item)
            for c in existing:
                if target_key(c) != key:
                    continue
                if (getattr(c, 'is_pub', False)
                        or getattr(c, 'is_private_view', False)):
                    return
        view = rast.ConstDef(span=item.span, name=name, type=item.type,
                             value=item.value, is_pub=False, attrs=item.attrs)
        view.source_file = item.source_file
        view.is_private_view = True
        self.constants.setdefault(name, []).append(view)

    def _consts_equal(self, a: rast.ConstDef, b: rast.ConstDef) -> bool:
        """Check if two constant definitions are equivalent."""
        if a.name != b.name:
            return False
        if not self._types_equal(a.type, b.type):
            return False
        # Compare values
        return self._exprs_equal(a.value, b.value)

    def _exprs_equal(self, a: rast.Expr, b: rast.Expr) -> bool:
        """Check if two expressions are structurally equivalent."""
        if type(a) != type(b):
            return False
        if isinstance(a, rast.IntLit):
            return a.value == b.value
        if isinstance(a, rast.BoolLit):
            return a.value == b.value
        if isinstance(a, rast.StringLit):
            return a.value == b.value
        if isinstance(a, rast.ArrayLit):
            if len(a.elements) != len(b.elements):
                return False
            return all(self._exprs_equal(ae, be) for ae, be in zip(a.elements, b.elements))
        if isinstance(a, rast.ArrayFill):
            return self._exprs_equal(a.value, b.value) and self._exprs_equal(a.count, b.count)
        # Compound constant expressions: `-1`, `!0xF0`, `A | B`,
        # `-1 as i64`. Two definitions are the same iff they are structurally
        # identical; an Ident compares by name because both definitions
        # resolve in the same merged constant namespace.
        if isinstance(a, rast.UnaryOp):
            return a.op == b.op and self._exprs_equal(a.operand, b.operand)
        if isinstance(a, rast.BinOp):
            return (a.op == b.op and self._exprs_equal(a.left, b.left)
                    and self._exprs_equal(a.right, b.right))
        if isinstance(a, rast.Ident):
            return a.name == b.name
        if isinstance(a, rast.Cast):
            return self._exprs_equal(a.expr, b.expr) and self._types_equal(a.target, b.target)
        # For other expression types, conservatively return False
        return False

    def _types_equal(self, a: rast.Type, b: rast.Type) -> bool:
        """Do two types say the same?"""
        return _same_type_text(a, b)

    def _type_aliases_equal(self, a: rast.TypeAlias, b: rast.TypeAlias) -> bool:
        """Check if two type alias definitions are equivalent."""
        if a.name != b.name:
            return False
        return self._types_equal(a.target, b.target)


def resolve_imports(
    module: rast.Module,
    source_path: str,
    project_root: Optional[str] = None,
    use_cache: bool = True,
    dependencies: Optional[Dict[str, DependencyMapping]] = None,
    source_roots: Optional[List[str]] = None
) -> rast.Module:
    """Convenience function to resolve all imports in a module.

    Args:
        module: The parsed module with potential Import nodes
        source_path: Path to the source file
        project_root: Optional explicit project root (auto-detected if not provided)
        use_cache: Whether to use .ritz-meta caching (default True)
        dependencies: RFC #109 dependency mappings for namespace resolution
        source_roots: List of source directories to search for imports

    Returns:
        New module with all imported items merged in
    """
    resolver = ImportResolver(project_root, use_cache=use_cache, dependencies=dependencies, source_roots=source_roots)
    return resolver.resolve(module, source_path)


def order_source_files(processed_files: Iterable[str], main_file: str) -> List[str]:
    """Put a set of resolved source files into a stable compile order.

    Returns every file in `processed_files` except `main_file`, sorted by its
    POSIX path, with `main_file` appended last.

    Why this exists (AGAST #1286): `ImportResolver.processed_files` is a
    `set`, which it should be — it is a membership check, and `_process_import`
    hits it once per import to skip already-resolved modules. But iterating a
    set of strings yields a *hash-seed-dependent* order: CPython randomises
    string hashing per process unless `PYTHONHASHSEED` is pinned, so the same
    tree produced a different compile order on every single build. Because the
    build stops at the first file that fails to compile, a project with N
    independently-broken files reported a different one of the N each run —
    `./rz build tempest` rotated between three unrelated "root causes" with
    zero changes to the tree.

    The sort happens *here*, where the ordered collection is built, rather
    than in any caller — a future caller that forgets to sort would silently
    reintroduce the nondeterminism. This mirrors
    `cache.py::_collect_ritz0_sources`, which sorts its `os.walk` result by
    relative POSIX path for exactly the same reason.

    `main_file` stays last because callers depend on it: `build.py` does
    `all_sources.insert(-1, src)` to splice extra sources in "before main".

    Args:
        processed_files: All resolved source paths (absolute), in any order.
        main_file: The entry-point source path, which must come last.

    Returns:
        Deterministically ordered list: sorted imports first, `main_file` last.
    """
    ordered = sorted(
        (f for f in processed_files if f != main_file),
        key=lambda f: PurePath(f).as_posix(),
    )
    ordered.append(main_file)
    return ordered


def collect_all_source_files(
    source_path: str,
    project_root: Optional[str] = None,
    dependencies: Optional[Dict[str, DependencyMapping]] = None,
    source_roots: Optional[List[str]] = None
) -> List[str]:
    """The `files` of `collect_closure`: main + all imports, in order."""
    return collect_closure(source_path, project_root, dependencies, source_roots)["files"]


def collect_closure(
    source_path: str,
    project_root: str | None = None,
    dependencies: dict[str, DependencyMapping] | None = None,
    source_roots: list[str] | None = None
) -> dict[str, list[str]]:
    """Collect all source files needed for a module (main + all imports).

    This does a "dry run" of import resolution to discover all required files.
    Used by build systems to know what files to compile before linking.

    Args:
        source_path: Path to the main source file
        project_root: Optional explicit project root (auto-detected if not provided)
        dependencies: RFC #109 dependency mappings for namespace resolution
        source_roots: List of source directories to search for imports

    Returns:
        `files`: absolute paths to all required source files, in a
        deterministic order (imports sorted by POSIX path first, main file
        last), stable across processes regardless of `PYTHONHASHSEED` (see
        `order_source_files`). `misses`: every candidate probed and found
        missing before a hit, and `configs`: the ritz.toml files that
        registered an imported namespace; together with the files' contents,
        what the closure depends on (AGAST #2030, #2087). build.py records
        all three to skip re-resolving an unchanged closure (AGAST #4775).
    """
    # Ensure ritz0 directory is in path for local imports
    import sys
    ritz0_dir = str(Path(__file__).parent)
    if ritz0_dir not in sys.path:
        sys.path.insert(0, ritz0_dir)

    # Don't use the .ritz-meta cache - it writes stub metadata that could
    # interfere with later compilation that needs full function bodies.
    # Module interfaces (G9) are safe: they keep every import,
    # and are the same entries the compiler loads next.
    use_interfaces = module_interface.enabled()
    resolver = ImportResolver(project_root, use_cache=False, dependencies=dependencies,
                              source_roots=source_roots, use_interfaces=use_interfaces)
    source_path = str(Path(source_path).resolve())

    # Parse main module (only its imports matter here)
    if use_interfaces:
        module = module_interface.load_interface(source_path)
    else:
        module = module_interface.parse_source(Path(source_path).read_text(), source_path)

    # Resolve imports (this populates resolver.processed_files)
    resolver.resolve(module, source_path, closure_only=True)

    return {
        "files": order_source_files(resolver.processed_files, source_path),
        "misses": sorted(resolver.missed_candidates),
        "configs": sorted(resolver.config_files),
    }
