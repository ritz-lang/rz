"""
Ritz Token Definitions

Token types for the ritz0 lexer.
"""

from enum import Enum, auto
from dataclasses import dataclass
from typing import Any, List, Optional, Tuple


class TokenType(Enum):
    # Literals
    INT = auto()
    FLOAT = auto()
    STRING = auto()
    CSTRING = auto()        # C-string literal: c"hello" -> *u8 (null-terminated)
    # Note: SPAN_STRING (s"...") is gone: bare "..."
    # produces StrView which is layout-compatible.
    CHAR = auto()
    REGEX = auto()

    # Identifiers and keywords
    IDENT = auto()
    FN = auto()
    LET = auto()
    VAR = auto()
    IF = auto()
    ELSE = auto()
    WHILE = auto()
    FOR = auto()
    IN = auto()
    MATCH = auto()
    RETURN = auto()
    STRUCT = auto()
    ENUM = auto()
    IMPORT = auto()
    EXTERN = auto()
    TRUE = auto()
    FALSE = auto()
    UNSAFE = auto()
    CONST = auto()
    ASSERT = auto()
    STATIC_ASSERT = auto()
    BREAK = auto()
    CONTINUE = auto()
    DEFER = auto()
    AS = auto()
    TYPE = auto()
    TRAIT = auto()
    IMPL = auto()
    DYN = auto()           # reserved: refused wherever it appears
    MUT = auto()
    ASYNC = auto()
    AWAIT = auto()
    LOOP = auto()
    NULL = auto()
    HEAP = auto()
    PUB = auto()
    THEN = auto()          # then (for ternary: if cond then a else b)

    # Logical operators as keywords (pythonic style)
    AND = auto()           # and
    OR = auto()            # or
    NOT = auto()           # not

    # Kernel/freestanding support
    ASM = auto()           # asm keyword for inline assembly blocks
    ASM_LINE = auto()      # one raw line of an asm body (LANGUAGE_SPEC §18.6)

    # Operators
    PLUS = auto()          # +
    MINUS = auto()         # -
    STAR = auto()          # *
    SLASH = auto()         # /
    PERCENT = auto()       # %
    DOLLAR = auto()        # $ (AT&T syntax immediate prefix in asm)
    AMP = auto()           # &
    PIPE = auto()          # |
    CARET = auto()         # ^
    TILDE = auto()         # ~
    BANG = auto()          # !
    LT = auto()            # <
    GT = auto()            # >
    EQ = auto()            # =
    DOT = auto()           # .
    QUESTION = auto()      # ?

    # Multi-char operators
    EQEQ = auto()          # ==
    NEQ = auto()           # !=
    LEQ = auto()           # <=
    GEQ = auto()           # >=
    ARROW = auto()         # ->
    FATARROW = auto()      # =>
    DOTDOT = auto()        # ..
    DOTDOTEQ = auto()      # ..=
    AMPAMP = auto()        # &&
    PIPEPIPE = auto()      # ||
    PLUSEQ = auto()        # +=
    MINUSEQ = auto()       # -=
    STAREQ = auto()        # *=
    SLASHEQ = auto()       # /=
    # Wrapping arithmetic and its op= forms (LARB R63).
    PLUSPCT = auto()       # +%
    MINUSPCT = auto()      # -%
    STARPCT = auto()       # *%
    PLUSPCTEQ = auto()     # +%=
    MINUSPCTEQ = auto()    # -%=
    STARPCTEQ = auto()     # *%=
    COLONCOLON = auto()    # ::
    LSHIFT = auto()        # <<
    RSHIFT = auto()        # >>

    # RERITZ: New tokens for syntax overhaul
    # See RERITZ.md for full specification
    LBRACKET2 = auto()     # [[ (attribute start)
    RBRACKET2 = auto()     # ]] (attribute end)
    COLON_AMP = auto()     # :& (mutable borrow parameter)
    COLON_EQ = auto()      # := (move/ownership parameter)
    AT_AMP = auto()        # @& (mutable reference type / take mut ref)
    STAR_AMP = auto()      # *& (mutable raw pointer type)

    # Delimiters
    LPAREN = auto()        # (
    RPAREN = auto()        # )
    LBRACKET = auto()      # [
    RBRACKET = auto()      # ]
    LBRACE = auto()        # {
    RBRACE = auto()        # }
    COMMA = auto()         # ,
    COLON = auto()         # :
    SEMI = auto()          # ;

    # Indentation
    NEWLINE = auto()
    INDENT = auto()
    DEDENT = auto()

    # Attributes and address-of
    # NOTE: In RERITZ mode, @ means address-of, attributes use [[name]]
    # In legacy mode, @ is attribute prefix
    AT = auto()            # @ (legacy: attribute prefix, reritz: address-of)

    # Special
    EOF = auto()
    ERROR = auto()


KEYWORDS = {
    'fn': TokenType.FN,
    'let': TokenType.LET,
    'var': TokenType.VAR,
    'if': TokenType.IF,
    'else': TokenType.ELSE,
    'while': TokenType.WHILE,
    'for': TokenType.FOR,
    'in': TokenType.IN,
    'match': TokenType.MATCH,
    'return': TokenType.RETURN,
    'struct': TokenType.STRUCT,
    'enum': TokenType.ENUM,
    'import': TokenType.IMPORT,
    'extern': TokenType.EXTERN,
    'true': TokenType.TRUE,
    'false': TokenType.FALSE,
    'unsafe': TokenType.UNSAFE,
    'const': TokenType.CONST,
    'assert': TokenType.ASSERT,
    'static_assert': TokenType.STATIC_ASSERT,
    'break': TokenType.BREAK,
    'continue': TokenType.CONTINUE,
    'defer': TokenType.DEFER,
    'as': TokenType.AS,
    'type': TokenType.TYPE,
    'trait': TokenType.TRAIT,
    'impl': TokenType.IMPL,
    'dyn': TokenType.DYN,
    'mut': TokenType.MUT,
    'async': TokenType.ASYNC,
    'await': TokenType.AWAIT,
    'loop': TokenType.LOOP,
    'null': TokenType.NULL,
    'heap': TokenType.HEAP,
    'pub': TokenType.PUB,
    'then': TokenType.THEN,
    'for': TokenType.FOR,
    'asm': TokenType.ASM,
    'and': TokenType.AND,
    'or': TokenType.OR,
    'not': TokenType.NOT,
}


@dataclass
class Span:
    """Source location information."""
    file: str
    line: int
    column: int
    length: int

    def __repr__(self) -> str:
        return f"{self.file}:{self.line}:{self.column}"


@dataclass
class Token:
    """A lexical token."""
    type: TokenType
    value: Any
    span: Span
    # Numeric literal type suffix, e.g. the `u32` in `0u32`. None otherwise.
    suffix: Optional[str] = None
    # A plain "..." literal's text as the print / eprint builtins write it:
    # `value` with `{{` / `}}` collapsed to one brace. None
    # for every other token.
    print_value: Optional[str] = None
    # A "..." literal holding matched `{expr}` placeholders: its print-time
    # split, (parts, expression source strings), with len(parts) ==
    # len(exprs) + 1 and `{{` / `}}` collapsed in the parts. Only print /
    # eprint use it; `value` is the plain literal. None otherwise.
    interp: Optional[Tuple[List[str], List[str]]] = None
    # A literal's source text as written (`"a\n"`, `c"x"`, `0xFF`, `'a'`),
    # for diagnostics that quote the token as ritz1 does. None
    # for every other token: their `value` is their text.
    raw: Optional[str] = None
    # A "..." literal's first `{` whose matching `}` lies only past an
    # escaped quote (`"{\"x\"}"`): its span, for the print builtins to
    # refuse. None otherwise.
    quoted_brace: Optional[Span] = None

    def __repr__(self) -> str:
        if self.value is not None:
            return f"Token({self.type.name}, {self.value!r}, {self.span})"
        return f"Token({self.type.name}, {self.span})"
