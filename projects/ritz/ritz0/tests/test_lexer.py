"""
Tests for the Ritz lexer.
"""

import pytest
from lexer import Lexer, tokenize, LexerError
from tokens import TokenType, Token


def _written(source: str) -> list[Token]:
    """The source's tokens, less the line end a last line without a newline
    gets (TestEndOfFile's subject)."""
    toks = tokenize(source)
    if not source.endswith("\n"):
        for i, t in enumerate(toks):
            if t.type == TokenType.NEWLINE and all(
                    u.type in (TokenType.DEDENT, TokenType.EOF) for u in toks[i + 1:]):
                return toks[:i] + toks[i + 1:]
    return toks


def token_types(source: str) -> list[TokenType]:
    """Helper to get just token types from source."""
    return [t.type for t in _written(source)]


def token_values(source: str) -> list[tuple[TokenType, any]]:
    """Helper to get token types and values."""
    return [(t.type, t.value) for t in _written(source)]


class TestEndOfFile:
    """ritz1's lexer_next_token gives the same tokens at the end of a file."""

    @pytest.mark.parametrize("source", ["x", "x\n", "x  # c", "f\n  x", "f\n  x\n"])
    def test_the_last_line_ends_with_or_without_a_newline(self, source):
        types = [t.type for t in tokenize(source)]
        assert types == [t.type for t in tokenize(source.rstrip("\n") + "\n")]
        assert TokenType.NEWLINE in types

    def test_an_open_bracket_ends_no_line_and_closes_no_block(self):
        types = [t.type for t in tokenize("f\n  g(1\n")]
        assert types[-2:] == [TokenType.INT, TokenType.EOF]


class TestBasicTokens:
    def test_empty_source(self):
        assert token_types("") == [TokenType.EOF]

    def test_simple_identifier(self):
        assert token_values("foo") == [
            (TokenType.IDENT, "foo"),
            (TokenType.EOF, None),
        ]

    def test_keywords(self):
        tokens = token_types("fn let var if else while for in match return struct enum import")
        assert tokens == [
            TokenType.FN, TokenType.LET, TokenType.VAR, TokenType.IF,
            TokenType.ELSE, TokenType.WHILE, TokenType.FOR, TokenType.IN,
            TokenType.MATCH, TokenType.RETURN, TokenType.STRUCT, TokenType.ENUM,
            TokenType.IMPORT, TokenType.EOF,
        ]

    def test_true_false(self):
        tokens = token_types("true false")
        assert tokens == [TokenType.TRUE, TokenType.FALSE, TokenType.EOF]


class TestNumbers:
    def test_integer(self):
        assert token_values("42") == [(TokenType.INT, 42), (TokenType.EOF, None)]

    def test_integer_with_underscores(self):
        assert token_values("1_000_000") == [(TokenType.INT, 1000000), (TokenType.EOF, None)]

    def test_hex(self):
        assert token_values("0xFF") == [(TokenType.INT, 255), (TokenType.EOF, None)]

    def test_binary(self):
        assert token_values("0b1010") == [(TokenType.INT, 10), (TokenType.EOF, None)]

    def test_float(self):
        assert token_values("3.14") == [(TokenType.FLOAT, 3.14), (TokenType.EOF, None)]

    def test_float_exponent(self):
        assert token_values("1e10") == [(TokenType.FLOAT, 1e10), (TokenType.EOF, None)]
        assert token_values("1.5e-3") == [(TokenType.FLOAT, 1.5e-3), (TokenType.EOF, None)]

    # A number right after `.` is a tuple field, so `p.0.1` is
    # the path p . 0 . 1 and not p . FLOAT(0.1), as in Rust.
    def test_field_after_dot_is_not_a_float(self):
        assert token_values("p.0.1") == [
            (TokenType.IDENT, "p"), (TokenType.DOT, "."), (TokenType.INT, 0),
            (TokenType.DOT, "."), (TokenType.INT, 1), (TokenType.EOF, None),
        ]

    def test_float_not_after_dot_still_lexes(self):
        assert token_values("x = 0.1") == [
            (TokenType.IDENT, "x"), (TokenType.EQ, "="),
            (TokenType.FLOAT, 0.1), (TokenType.EOF, None),
        ]


class TestStrings:
    def test_simple_string(self):
        assert token_values('"hello"') == [
            (TokenType.STRING, "hello"),
            (TokenType.EOF, None),
        ]

    def test_string_escape_sequences(self):
        assert token_values(r'"hello\nworld"') == [
            (TokenType.STRING, "hello\nworld"),
            (TokenType.EOF, None),
        ]

    def test_string_all_escapes(self):
        assert token_values(r'"\n\t\r\\\"\0"') == [
            (TokenType.STRING, "\n\t\r\\\"\0"),
            (TokenType.EOF, None),
        ]

    def test_unterminated_string(self):
        with pytest.raises(LexerError):
            _written('"hello')


class TestCStrings:
    """Tests for C-string literals: c"..." -> *u8 (null-terminated)"""

    def test_cstring_basic(self):
        assert token_values('c"hello"') == [
            (TokenType.CSTRING, "hello"),
            (TokenType.EOF, None),
        ]

    def test_cstring_empty(self):
        assert token_values('c""') == [
            (TokenType.CSTRING, ""),
            (TokenType.EOF, None),
        ]

    def test_cstring_escapes(self):
        assert token_values(r'c"a\nb\tc"') == [
            (TokenType.CSTRING, "a\nb\tc"),
            (TokenType.EOF, None),
        ]

    def test_cstring_literal_braces(self):
        """Braces in C-strings are literal, not interpolation."""
        assert token_values('c"hello {world}"') == [
            (TokenType.CSTRING, "hello {world}"),
            (TokenType.EOF, None),
        ]

    def test_cstring_unterminated(self):
        with pytest.raises(LexerError):
            _written('c"hello')

    def test_cstring_not_ident(self):
        """c followed by non-quote is an identifier."""
        assert token_values('c "hello"') == [
            (TokenType.IDENT, "c"),
            (TokenType.STRING, "hello"),
            (TokenType.EOF, None),
        ]

    def test_cstring_in_expression(self):
        """C-string in typical usage context."""
        tokens = token_values('let s: *u8 = c"test"')
        assert (TokenType.CSTRING, "test") in tokens


class TestSpanStringsRemoved:
    """AGAST #98: s"..." prefix removed — a leading 's' followed by a quoted
    string is now lexed as an ident + bare string (bare strings produce
    StrView which is layout-compatible with the old Span<u8> semantics)."""

    def test_s_prefix_no_longer_produces_span_string(self):
        # `s"hello"` lexes as IDENT('s') followed by STRING('hello').
        assert token_values('s"hello"') == [
            (TokenType.IDENT, "s"),
            (TokenType.STRING, "hello"),
            (TokenType.EOF, None),
        ]

    def test_s_followed_by_space_and_string_still_tokenises(self):
        assert token_values('s "hello"') == [
            (TokenType.IDENT, "s"),
            (TokenType.STRING, "hello"),
            (TokenType.EOF, None),
        ]


class TestOperators:
    def test_single_char_operators(self):
        assert token_types("+ - * / % & | ^ ~ !") == [
            TokenType.PLUS, TokenType.MINUS, TokenType.STAR, TokenType.SLASH,
            TokenType.PERCENT, TokenType.AMP, TokenType.PIPE, TokenType.CARET,
            TokenType.TILDE, TokenType.BANG, TokenType.EOF,
        ]

    def test_comparison_operators(self):
        assert token_types("< > == != <= >=") == [
            TokenType.LT, TokenType.GT, TokenType.EQEQ, TokenType.NEQ,
            TokenType.LEQ, TokenType.GEQ, TokenType.EOF,
        ]

    def test_arrows(self):
        assert token_types("-> =>") == [TokenType.ARROW, TokenType.FATARROW, TokenType.EOF]

    def test_logical_operators(self):
        assert token_types("&& ||") == [TokenType.AMPAMP, TokenType.PIPEPIPE, TokenType.EOF]

    def test_compound_assignment(self):
        assert token_types("+= -= *= /=") == [
            TokenType.PLUSEQ, TokenType.MINUSEQ, TokenType.STAREQ,
            TokenType.SLASHEQ, TokenType.EOF,
        ]


class TestDelimiters:
    def test_parens_brackets_braces(self):
        assert token_types("( ) [ ] { }") == [
            TokenType.LPAREN, TokenType.RPAREN, TokenType.LBRACKET,
            TokenType.RBRACKET, TokenType.LBRACE, TokenType.RBRACE,
            TokenType.EOF,
        ]

    def test_punctuation(self):
        assert token_types(", : ; . .. ? ::") == [
            TokenType.COMMA, TokenType.COLON, TokenType.SEMI, TokenType.DOT,
            TokenType.DOTDOT, TokenType.QUESTION, TokenType.COLONCOLON,
            TokenType.EOF,
        ]

    def test_range_operators(self):
        """Test exclusive (..) and inclusive (..=) range operators."""
        assert token_types("0..10") == [
            TokenType.INT, TokenType.DOTDOT, TokenType.INT, TokenType.EOF
        ]
        assert token_types("0..=10") == [
            TokenType.INT, TokenType.DOTDOTEQ, TokenType.INT, TokenType.EOF
        ]
        assert token_values("..=") == [(TokenType.DOTDOTEQ, "..="), (TokenType.EOF, None)]


class TestComments:
    def test_line_comment(self):
        assert token_types("foo # comment\nbar") == [
            TokenType.IDENT, TokenType.NEWLINE, TokenType.IDENT, TokenType.EOF,
        ]

    def test_comment_at_eof(self):
        assert token_types("foo # comment") == [TokenType.IDENT, TokenType.EOF]


class TestIndentation:
    def test_simple_indent(self):
        source = "fn main()\n  print(\"hello\")"
        tokens = token_types(source)
        assert tokens == [
            TokenType.FN, TokenType.IDENT, TokenType.LPAREN, TokenType.RPAREN,
            TokenType.NEWLINE,
            TokenType.INDENT,
            TokenType.IDENT, TokenType.LPAREN, TokenType.STRING, TokenType.RPAREN,
            TokenType.DEDENT, TokenType.EOF,
        ]

    def test_nested_indent(self):
        source = "if x\n  if y\n    print(z)"
        tokens = token_types(source)
        assert tokens == [
            TokenType.IF, TokenType.IDENT,
            TokenType.NEWLINE,
            TokenType.INDENT,
            TokenType.IF, TokenType.IDENT,
            TokenType.NEWLINE,
            TokenType.INDENT,
            TokenType.IDENT, TokenType.LPAREN, TokenType.IDENT, TokenType.RPAREN,
            TokenType.DEDENT, TokenType.DEDENT, TokenType.EOF,
        ]

    def test_dedent_multiple_levels(self):
        source = "fn main()\n  if true\n    print(\"a\")\n  print(\"b\")"
        tokens = token_types(source)
        # After print("a"), we dedent back to 2-space level
        assert TokenType.INDENT in tokens
        assert TokenType.DEDENT in tokens

    def test_blank_lines_ignored(self):
        source = "fn main()\n\n  print(\"hello\")"
        tokens = token_types(source)
        assert TokenType.INDENT in tokens


class TestHelloWorld:
    """Test tokenizing our hello world example."""

    def test_hello_main(self):
        source = 'import ritzlib.fmt.print\n\nfn main()\n  print("Hello, Ritz!\\n")'
        tokens = token_values(source)

        expected = [
            (TokenType.IMPORT, "import"),
            (TokenType.IDENT, "ritzlib"),
            (TokenType.DOT, "."),
            (TokenType.IDENT, "fmt"),
            (TokenType.DOT, "."),
            (TokenType.IDENT, "print"),
            (TokenType.NEWLINE, None),
            (TokenType.NEWLINE, None),
            (TokenType.FN, "fn"),
            (TokenType.IDENT, "main"),
            (TokenType.LPAREN, "("),
            (TokenType.RPAREN, ")"),
            (TokenType.NEWLINE, None),
            (TokenType.INDENT, None),
            (TokenType.IDENT, "print"),
            (TokenType.LPAREN, "("),
            (TokenType.STRING, "Hello, Ritz!\n"),
            (TokenType.RPAREN, ")"),
            (TokenType.DEDENT, None),
            (TokenType.EOF, None),
        ]
        assert tokens == expected


class TestAsyncKeywords:
    """Test async and await keywords."""

    def test_async_keyword(self):
        tokens = token_values("async")
        assert tokens == [(TokenType.ASYNC, "async"), (TokenType.EOF, None)]

    def test_await_keyword(self):
        tokens = token_values("await")
        assert tokens == [(TokenType.AWAIT, "await"), (TokenType.EOF, None)]

    def test_async_fn(self):
        source = "async fn foo()"
        tokens = token_types(source)
        assert TokenType.ASYNC in tokens
        assert TokenType.FN in tokens

    def test_await_expression(self):
        source = "await foo()"
        tokens = token_types(source)
        assert TokenType.AWAIT in tokens
        assert TokenType.IDENT in tokens


# ============================================================================
# RERITZ Syntax Tests
# ============================================================================

def reritz_token_types(source: str) -> list[TokenType]:
    """Helper to get token types."""
    return [t.type for t in _written(source)]


def reritz_token_values(source: str) -> list[tuple[TokenType, any]]:
    """Helper to get token types and values."""
    return [(t.type, t.value) for t in _written(source)]


class TestReritzAttributes:
    """Test [[attribute]] syntax in RERITZ mode.

    NOTE: The lexer only tokenizes [[ as LBRACKET2 but NOT ]] as RBRACKET2.
    This is intentional to avoid ambiguity with nested array indexing like foo[bar[x]].
    The parser handles ]] by looking for two consecutive RBRACKET tokens.
    """

    def test_double_bracket_attribute(self):
        """[[test]] should tokenize as LBRACKET2 + IDENT + RBRACKET + RBRACKET"""
        tokens = reritz_token_values("[[test]]")
        # Note: ]] becomes two RBRACKET tokens, not RBRACKET2
        assert tokens == [
            (TokenType.LBRACKET2, "[["),
            (TokenType.IDENT, "test"),
            (TokenType.RBRACKET, "]"),
            (TokenType.RBRACKET, "]"),
            (TokenType.EOF, None),
        ]

    def test_multiple_attributes(self):
        """[[test, inline]] - multiple attributes"""
        tokens = reritz_token_types("[[test, inline]]")
        # Note: ]] becomes two RBRACKET tokens
        assert tokens == [
            TokenType.LBRACKET2,
            TokenType.IDENT,
            TokenType.COMMA,
            TokenType.IDENT,
            TokenType.RBRACKET,
            TokenType.RBRACKET,
            TokenType.EOF,
        ]

    def test_attribute_with_arg(self):
        """[[ignore("slow")]] - attribute with argument"""
        tokens = reritz_token_types('[[ignore("slow")]]')
        # Note: ]] becomes two RBRACKET tokens
        assert tokens == [
            TokenType.LBRACKET2,
            TokenType.IDENT,
            TokenType.LPAREN,
            TokenType.STRING,
            TokenType.RPAREN,
            TokenType.RBRACKET,
            TokenType.RBRACKET,
            TokenType.EOF,
        ]

    def test_double_brackets_work_in_legacy_mode(self):
        """[[ should work in BOTH legacy and RERITZ modes for gradual migration"""
        tokens = token_values("[[test]]")  # Legacy mode
        # Note: ]] becomes two RBRACKET tokens
        assert tokens == [
            (TokenType.LBRACKET2, "[["),
            (TokenType.IDENT, "test"),
            (TokenType.RBRACKET, "]"),
            (TokenType.RBRACKET, "]"),
            (TokenType.EOF, None),
        ]


class TestReritzParameterModifiers:
    """Test :& and := parameter modifier tokens."""

    def test_colon_amp_mutable_borrow(self):
        """:& for mutable borrow parameters"""
        tokens = reritz_token_values("x:& i32")
        assert tokens == [
            (TokenType.IDENT, "x"),
            (TokenType.COLON_AMP, ":&"),
            (TokenType.IDENT, "i32"),
            (TokenType.EOF, None),
        ]

    def test_colon_eq_move(self):
        """:= for move/ownership parameters"""
        tokens = reritz_token_values("conn:= Connection")
        assert tokens == [
            (TokenType.IDENT, "conn"),
            (TokenType.COLON_EQ, ":="),
            (TokenType.IDENT, "Connection"),
            (TokenType.EOF, None),
        ]


class TestReritzReferenceTypes:
    """Test @& for mutable reference types."""

    def test_at_amp_mutable_ref(self):
        """@& for mutable reference type"""
        tokens = reritz_token_values("@&User")
        assert tokens == [
            (TokenType.AT_AMP, "@&"),
            (TokenType.IDENT, "User"),
            (TokenType.EOF, None),
        ]

    def test_at_immutable_ref(self):
        """@ alone for immutable reference (address-of)"""
        tokens = reritz_token_values("@x")
        assert tokens == [
            (TokenType.AT, "@"),
            (TokenType.IDENT, "x"),
            (TokenType.EOF, None),
        ]

    def test_star_amp_mutable_ptr(self):
        """*& for mutable raw pointer type"""
        tokens = reritz_token_values("*&u8")
        assert tokens == [
            (TokenType.STAR_AMP, "*&"),
            (TokenType.IDENT, "u8"),
            (TokenType.EOF, None),
        ]

    def test_legacy_at_is_attribute(self):
        """In legacy mode, @ is attribute prefix"""
        tokens = token_values("@test")  # Legacy mode
        assert tokens == [
            (TokenType.AT, "@"),
            (TokenType.IDENT, "test"),
            (TokenType.EOF, None),
        ]


class TestReritzFunctionSignatures:
    """Test complete function signatures in RERITZ mode."""

    def test_const_borrow_param(self):
        """fn read(data: Connection) - const borrow (default)"""
        tokens = reritz_token_types("fn read(data: Connection)")
        assert tokens == [
            TokenType.FN,
            TokenType.IDENT,
            TokenType.LPAREN,
            TokenType.IDENT,
            TokenType.COLON,
            TokenType.IDENT,
            TokenType.RPAREN,
            TokenType.EOF,
        ]

    def test_mutable_borrow_param(self):
        """fn modify(data:& Connection) - mutable borrow"""
        tokens = reritz_token_types("fn modify(data:& Connection)")
        assert tokens == [
            TokenType.FN,
            TokenType.IDENT,
            TokenType.LPAREN,
            TokenType.IDENT,
            TokenType.COLON_AMP,
            TokenType.IDENT,
            TokenType.RPAREN,
            TokenType.EOF,
        ]

    def test_move_param(self):
        """fn consume(data:= Connection) - move ownership"""
        tokens = reritz_token_types("fn consume(data:= Connection)")
        assert tokens == [
            TokenType.FN,
            TokenType.IDENT,
            TokenType.LPAREN,
            TokenType.IDENT,
            TokenType.COLON_EQ,
            TokenType.IDENT,
            TokenType.RPAREN,
            TokenType.EOF,
        ]

    def test_ref_return_type(self):
        """fn get() -> @User - returns immutable reference"""
        tokens = reritz_token_types("fn get() -> @User")
        assert tokens == [
            TokenType.FN,
            TokenType.IDENT,
            TokenType.LPAREN,
            TokenType.RPAREN,
            TokenType.ARROW,
            TokenType.AT,
            TokenType.IDENT,
            TokenType.EOF,
        ]

    def test_mut_ref_return_type(self):
        """fn get_mut() -> @&User - returns mutable reference"""
        tokens = reritz_token_types("fn get_mut() -> @&User")
        assert tokens == [
            TokenType.FN,
            TokenType.IDENT,
            TokenType.LPAREN,
            TokenType.RPAREN,
            TokenType.ARROW,
            TokenType.AT_AMP,
            TokenType.IDENT,
            TokenType.EOF,
        ]


class TestReritzAttributedFunction:
    """Test complete attributed function in RERITZ mode.

    NOTE: The lexer only tokenizes [[ as LBRACKET2 but NOT ]] as RBRACKET2.
    The parser handles ]] by looking for two consecutive RBRACKET tokens.
    """

    def test_test_attribute_function(self):
        """[[test]] fn test_foo() - complete test function"""
        source = """[[test]]
fn test_foo()"""
        tokens = reritz_token_types(source)
        # Note: ]] becomes two RBRACKET tokens
        expected = [
            TokenType.LBRACKET2,
            TokenType.IDENT,  # test
            TokenType.RBRACKET,
            TokenType.RBRACKET,
            TokenType.NEWLINE,
            TokenType.FN,
            TokenType.IDENT,  # test_foo
            TokenType.LPAREN,
            TokenType.RPAREN,
            TokenType.EOF,
        ]
        assert tokens == expected

    def test_inline_attribute(self):
        """[[inline]] fn fast() - inline attribute"""
        source = "[[inline]] fn fast()"
        tokens = reritz_token_types(source)
        assert TokenType.LBRACKET2 in tokens
        # Note: ]] becomes two RBRACKET tokens, not RBRACKET2
        assert TokenType.RBRACKET in tokens
        assert TokenType.FN in tokens


class TestReritzAsmKeyword:
    """Test asm keyword for Issue #118."""

    def test_asm_keyword(self):
        """asm is a keyword"""
        tokens = reritz_token_values("asm")
        assert tokens == [
            (TokenType.ASM, "asm"),
            (TokenType.EOF, None),
        ]

    def test_asm_in_function(self):
        """asm x86_64: introduces assembly block"""
        source = "asm x86_64"
        tokens = reritz_token_types(source)
        assert tokens == [
            TokenType.ASM,
            TokenType.IDENT,
            TokenType.EOF,
        ]


class TestStringBraceLiterals:
    """Tests for literal braces in regular strings (not interpolation)."""

    def test_lone_open_brace_string(self):
        """String containing just '{' should be a literal string, not interpolation."""
        result = token_values('"{"')
        assert result == [
            (TokenType.STRING, "{"),
            (TokenType.EOF, None),
        ]

    def test_open_brace_at_end_of_string(self):
        """String ending with '{' should be literal, not interpolation."""
        result = token_values('"hello{"')
        assert result == [
            (TokenType.STRING, "hello{"),
            (TokenType.EOF, None),
        ]

    def test_unmatched_brace_in_string(self):
        """String with { but no matching } should treat { as literal."""
        result = token_values('"a { b"')
        assert result == [
            (TokenType.STRING, "a { b"),
            (TokenType.EOF, None),
        ]

    def test_valid_interpolation_still_works(self):
        """A matched {expr} is a plain STRING carrying its print-time split.

        AGAST #2102: the literal keeps its braces; only print / eprint use
        `interp`.
        """
        tok = _written('"hello {name}!"')[0]
        assert (tok.type, tok.value) == (TokenType.STRING, "hello {name}!")
        assert tok.interp == (["hello ", "!"], ["name"])

    def test_escaped_brace_still_works(self):
        r"""Escaped \{ should still produce literal brace."""
        result = token_values(r'"\{"')
        assert result == [
            (TokenType.STRING, "{"),
            (TokenType.EOF, None),
        ]

    def test_double_brace_kept_in_plain_value(self):
        """AGAST #1913: `{{`/`}}` are print's escape, not the literal's.

        The value a "..." has everywhere else keeps both braces, as in ritz1.
        """
        result = token_values('"{{hello}}"')
        assert result == [
            (TokenType.STRING, "{{hello}}"),
            (TokenType.EOF, None),
        ]

    def test_double_brace_collapsed_in_print_value(self):
        """AGAST #1913: print/eprint still read `{{` as one brace."""
        tok = _written('"{{hello}}"')[0]
        assert tok.print_value == "{hello}"

    def test_backslash_brace_then_brace_print_value(self):
        r"""`\{{` is an escaped brace then a lone `{`: two braces in print too.

        Collapsing the cooked text after the fact would give one.
        """
        tok = _written(r'"\{{"')[0]
        assert (tok.value, tok.print_value) == ("{{", "{{")

    def test_plain_string_print_value_matches_value(self):
        tok = _written(r'"a } b { c\n"')[0]
        assert (tok.value, tok.print_value) == ("a } b { c\n", "a } b { c\n")

    def test_interp_parts_still_collapse(self):
        """`interp` parts are only printed, so they collapse; `value` keeps all."""
        tok = _written('"{{{x}}}"')[0]
        assert (tok.type, tok.value) == (TokenType.STRING, "{{{x}}}")
        assert tok.interp == (["{", "}"], ["x"])

    def test_interp_value_cooks_escapes_inside_placeholder(self):
        """AGAST #2102: the plain value cooks escapes, placeholder text included."""
        tok = _written(r'"\{a}\t{b\n}"')[0]
        assert tok.value == "{a}\t{b\n}"
        assert tok.interp == (["{a}\t", ""], ["b\\n"])

    def test_plain_string_has_no_interp(self):
        tok = _written('"a } b { c"')[0]
        assert tok.interp is None


class TestRunsAndColumns:
    """Whitespace, comments, indentation and identifiers are each consumed as
    one run (regex matches, not character by character): the runs must end
    where the old loops did, and columns must count every character."""

    def test_identifier_takes_unicode_letters_and_digits(self):
        # str.isalnum() is the rule: é and the superscript digit are in it.
        toks = _written("é²_x1 b")
        assert [(t.type, t.value, t.span.column) for t in toks[:2]] == [
            (TokenType.IDENT, "é²_x1", 1), (TokenType.IDENT, "b", 7)]

    def test_identifier_stops_at_a_non_breaking_space(self):
        # Not alphanumeric, so the identifier ends before it.
        with pytest.raises(LexerError, match=r"1:3: Unexpected character"):
            tokenize("ab\u00a0")

    def test_columns_after_blanks_and_a_comment(self):
        toks = tokenize("x \t # note\n    y\n")
        assert [(t.type, t.span.line, t.span.column) for t in toks[:2]] == [
            (TokenType.IDENT, 1, 1), (TokenType.NEWLINE, 1, 11)]
        y = next(t for t in toks if t.value == "y")
        assert (y.span.line, y.span.column) == (2, 5)

    def test_a_nul_ends_a_comment_as_end_of_file_does(self):
        with_nul = [(t.type, t.span.line, t.span.column) for t in tokenize("x # c\0y\n")]
        assert with_nul[0] == (TokenType.IDENT, 1, 1)
        # The NUL is the next character the tokenizer sees, at column 6.
        assert any(col == 6 for _, line, col in with_nul[1:] if line == 1)

    def test_comment_runs_to_end_of_file_without_a_newline(self):
        assert token_types("x # trailing") == [TokenType.IDENT, TokenType.EOF]

    def test_indentation_counts_spaces_only(self):
        toks = tokenize("f\n   g\n")
        g = next(t for t in toks if t.value == "g")
        assert g.span.column == 4
        with pytest.raises(LexerError, match="Tabs"):
            tokenize("f\n  \tg\n")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
