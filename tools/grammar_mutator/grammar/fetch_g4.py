#
# american fuzzy lop++ - grammar mutator
# --------------------------------------
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at:
#
#   http://www.apache.org/licenses/LICENSE-2.0
#
"""Fetch a sample .g4 grammar that the repository does not hold.

Usage: python -m grammar_mutator.grammar.fetch_g4 [--dest DIR] [--no-changes] NAME

Some grammars of grammars-v4 have no license statement, so the repository
does not hold their files. This module checks out the files of a grammar at
a pinned grammars-v4 commit (with git) and checks the SHA-256 of each file.
A grammar can have a short list of changes. The module applies them after
the check, and then checks a second SHA-256 of each changed file. It writes
the files only if all checks pass. If the files are already there with the
pinned SHA-256, it downloads nothing. --no-changes writes the fetched files
with no change, for a comparison.

The default folder is the folder of the grammar in the repository (for
example grammars/g4/ruby), relative to the current folder. Run the module
in the repository root, or give --dest.
"""

from __future__ import annotations

import argparse
import hashlib
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Sequence

from grammar_mutator.seeds.javascript import fetch_repo

GRAMMARS_V4 = "https://github.com/antlr/grammars-v4"


@dataclass(frozen=True)
class Change:
    """A change of a fetched file: replace `old` with `new`. `old` is one
    line or a part of one line, and the fetched file has it exactly `count`
    times. The change replaces each of them."""

    file: str
    old: str
    new: str
    count: int = 1


@dataclass(frozen=True)
class Grammar:
    commit: str  # the pinned grammars-v4 commit
    folder: str  # the folder of the grammar in grammars-v4
    files: dict[str, str]  # file name -> SHA-256 of the fetched file
    dest: str  # the folder of the grammar in this repository
    changes: tuple[Change, ...] = ()  # applied after the SHA-256 check
    changed: dict[str, str] = field(default_factory=dict)  # file name -> SHA-256 after the changes


# Each old text is one line or a part of one line of the fetched file. So
# this list holds as little upstream text as possible.
RUBY_CHANGES = (
    # A keyword as a method name after ".", "&.", or "::" (x.class, x.end),
    # arguments with no parentheses after such a method (foo.bar 1, 2), and
    # the call of a proc with ".()" (f.(1))
    Change(
        "RubyParser.g4",
        "(DOT | AMPDOT | COLON2) methodNamePart parenArgs? block?",
        "(DOT | AMPDOT | COLON2) (methodNamePart | keywordName) (parenArgs | commandArgs)? block?\n"
        "    | (DOT | AMPDOT | COLON2) IDENT_SCOPE+ (methodNamePart | keywordName) (parenArgs | commandArgs)? block?\n"
        "    | (DOT | AMPDOT) parenArgs block?",
    ),
    # yield with arguments and no parentheses (yield 1)
    Change("RubyParser.g4", "KW_YIELD parenArgs?", "KW_YIELD (parenArgs | commandArgs)?"),
    # The new rules. The first argument with no parentheses is only a simple
    # operand. The parser does not see spaces, so it cannot tell an argument
    # "-1" from a subtraction "- 1". Ruby reads "if", "unless", "while", and
    # "until" after a method name as modifiers. With a full expression as the
    # first argument, the parser looks ahead to the end of the file at each
    # modifier. Ruby ignores a newline after an open token (a comma, an open
    # bracket, an operator), so the argument lists take one there.
    Change(
        "RubyParser.g4",
        "// ---------- Literals ----------",
        """keywordName
    : KW_DEF | KW_END | KW_CLASS | KW_MODULE | KW_IF | KW_ELSIF | KW_ELSE | KW_UNLESS | KW_THEN
    | KW_WHILE | KW_UNTIL | KW_FOR | KW_IN | KW_DO | KW_CASE | KW_WHEN | KW_BEGIN | KW_RESCUE
    | KW_ENSURE | KW_RETRY | KW_RAISE | KW_RETURN | KW_BREAK | KW_NEXT | KW_REDO | KW_YIELD
    | KW_SELF | KW_NIL | KW_TRUE | KW_FALSE | KW_AND | KW_OR | KW_NOT | KW_SUPER | KW_ALIAS
    ;

callArgs
    : NEWLINE* (argItem (COMMA NEWLINE* argItem)* COMMA? NEWLINE*)?
    ;

bareArgs
    : argItem (COMMA NEWLINE* argItem)*
    ;

aliasName
    : methodNamePart
    | keywordName
    | SYMBOL
    ;

dsymLiteral
    : DSYM_START dqPart* DQ_STRING_END
    ;

commandArgs
    : commandArg (COMMA NEWLINE* argItem)*
    ;

doBody
    : stmtList (rescueClause+ elseClause?)? ensureClause?
    ;

commandArg
    : (LABEL | CONST_LABEL) expr?
    | SYMBOL_ARROW NEWLINE* expr
    | literal
    | variableRef
    | IDENTIFIER
    | KW_SELF
    | KW_NIL
    | KW_TRUE
    | KW_FALSE
    | lambdaLiteral
    ;

// ---------- Literals ----------""",
    ),
    # A variable with a sigil (@x, @@x, $g, $0, $!) is one token, as in Ruby.
    # The generator writes a space after each token, and Ruby rejects "@ x".
    Change("RubyParser.g4", "| IVAR_SIGIL IDENTIFIER", "| IVAR"),
    Change("RubyParser.g4", "| AT_AT IDENTIFIER", "| CVAR"),
    Change("RubyParser.g4", "| GVAR_SIGIL IDENTIFIER", "| GVAR"),
    Change(
        "RubyLexer.g4",
        "AT_AT: '@@';",
        r"""CVAR: '@@' VAR_NAME;
fragment VAR_NAME: [A-Za-z_] [A-Za-z0-9_]*;
fragment GVAR_NAME: VAR_NAME | '0' | [1-9] [0-9]* | [~*$?!@/\\;,.=:<>"&`'+];""",
    ),
    Change("RubyLexer.g4", "IVAR_SIGIL: '@';", "IVAR: '@' VAR_NAME;"),
    Change("RubyLexer.g4", "GVAR_SIGIL: '$';", "GVAR: '$' GVAR_NAME;"),
    Change("RubyLexer.g4", "DM_AT_AT: '@@' -> type(AT_AT);", "DM_CVAR: '@@' VAR_NAME -> type(CVAR);"),
    Change("RubyLexer.g4", "DM_IVAR_SIGIL: '@' -> type(IVAR_SIGIL);", "DM_IVAR: '@' VAR_NAME -> type(IVAR);"),
    Change("RubyLexer.g4", "DM_GVAR_SIGIL: '$' -> type(GVAR_SIGIL);", "DM_GVAR: '$' GVAR_NAME -> type(GVAR);"),
    # The forms of the mruby tests that the grammar did not accept. A call of
    # a method with a constant name (Integer("1"), Complex(1, 2))
    Change(
        "RubyParser.g4",
        "| IDENTIFIER (parenArgs | bareArgList)? block?",
        "| CONSTANT parenArgs block?\n    | IDENTIFIER (parenArgs | bareArgs)? block?\n"
        "    | IDENT_SCOPE+ (methodNamePart | keywordName) (parenArgs | commandArgs)? block?",
    ),
    Change(
        "RubyParser.g4",
        "| KW_SUPER (parenArgs | bareArgList)? block?",
        "| KW_SUPER (parenArgs | bareArgs)? block?",
    ),
    Change("RubyParser.g4", "| KW_RAISE (parenArgs | bareArgList)?", "| KW_RAISE (parenArgs | bareArgs)?"),
    # A newline after an open token, and a trailing comma, in the arguments,
    # an index, an array, and a hash
    Change("RubyParser.g4", "| LBRACK argList? RBRACK", "| LBRACK callArgs RBRACK"),
    Change("RubyParser.g4", "LPAREN argList? RPAREN", "LPAREN callArgs RPAREN"),
    Change("RubyParser.g4", ": LBRACK argList? RBRACK", ": LBRACK callArgs RBRACK"),
    Change("RubyParser.g4", "LBRACE hashEntries? RBRACE", "LBRACE NEWLINE* (hashEntries NEWLINE*)? RBRACE"),
    Change("RubyParser.g4", "hashEntry (COMMA hashEntry)* COMMA?", "hashEntry (COMMA NEWLINE* hashEntry)* COMMA?"),
    # A hash key ":a=>" is one token, so that the lexer does not read the
    # setter symbol ":a=" and then ">"
    Change("RubyParser.g4", ": expr ARROW expr", ": expr ARROW NEWLINE* expr\n    | SYMBOL_ARROW NEWLINE* expr"),
    Change(
        "RubyParser.g4",
        "| expr ARROW expr",
        "| expr ARROW NEWLINE* expr\n    | SYMBOL_ARROW NEWLINE* expr\n    | (DOT2 | DOT3) orOrExpr",
    ),
    # A newline after a binary operator, after "=" and the assignment
    # operators, and after "?" and ":" of the ternary operator
    Change("RubyParser.g4", "notExpr ((KW_AND | KW_OR) notExpr)*", "notExpr ((KW_AND | KW_OR) NEWLINE* notExpr)*"),
    Change("RubyParser.g4", "(OROR andAndExpr)*", "(OROR NEWLINE* andAndExpr)*"),
    Change("RubyParser.g4", "(ANDAND equalityExpr)*", "(ANDAND NEWLINE* equalityExpr)*"),
    Change("RubyParser.g4", "| MATCH | NMATCH) relExpr)*", "| MATCH | NMATCH) NEWLINE* relExpr)*"),
    Change("RubyParser.g4", "(GT | GEQ | LT | LEQ) bitorExpr)*", "(GT | GEQ | LT | LEQ) NEWLINE* bitorExpr)*"),
    Change("RubyParser.g4", "(PIPE | CARET) bitandExpr)*", "(PIPE | CARET) NEWLINE* bitandExpr)*"),
    Change("RubyParser.g4", "(AMP shiftExpr)*", "(AMP NEWLINE* shiftExpr)*"),
    Change("RubyParser.g4", "(LSHIFT | RSHIFT) addExpr)*", "(LSHIFT | RSHIFT) NEWLINE* addExpr)*"),
    Change("RubyParser.g4", "(PLUS | MINUS) mulExpr)*", "(PLUS | MINUS) NEWLINE* mulExpr)*"),
    Change(
        "RubyParser.g4",
        "(STAR | SLASH | PERCENT) unaryMinusExpr)*",
        "(STAR | SLASH | PERCENT) NEWLINE* unaryMinusExpr)*",
    ),
    # The power of a negative number (2 ** -1)
    Change("RubyParser.g4", "unaryExpr (POW powExpr)?", "unaryExpr (POW NEWLINE* unaryMinusExpr)?"),
    # A splat on the right side of "=" (a = *b)
    Change(
        "RubyParser.g4",
        "| CARET_ASSIGN | ANDAND_ASSIGN | OROR_ASSIGN) assignExpr)?",
        "| CARET_ASSIGN | ANDAND_ASSIGN | OROR_ASSIGN) NEWLINE* assignExpr\n"
        "                      | ASSIGN NEWLINE* STAR rescueModExpr)?",
    ),
    Change(
        "RubyParser.g4",
        "(QUESTION rangeExpr COLON rangeExpr)?",
        "(QUESTION NEWLINE* rangeExpr COLON NEWLINE* rangeExpr)?",
    ),
    # Splats on the right side of a multiple assignment (x, y = *a, *b)
    Change(
        "RubyParser.g4",
        "rescueModExpr (COMMA rescueModExpr)*",
        "STAR? rescueModExpr (COMMA NEWLINE* STAR? rescueModExpr)*",
    ),
    # A range with no start, as an argument or in parentheses ((..2),
    # a[...3]). In other places it could come after "not", and mruby rejects
    # that
    Change(
        "RubyParser.g4",
        "| LPAREN stmtList RPAREN",
        "| LPAREN stmtList RPAREN\n    | LPAREN (DOT2 | DOT3) orOrExpr RPAREN",
    ),
    # A splat in a when clause (when *list)
    Change("RubyParser.g4", "KW_WHEN expr (COMMA expr)*", "KW_WHEN STAR? expr (COMMA NEWLINE* STAR? expr)*"),
    # Block parameters: none ({||}, which the lexer reads as one token) and a
    # trailing comma (|a,|)
    Change(
        "RubyParser.g4",
        "PIPE paramList? (SEMI IDENTIFIER (COMMA IDENTIFIER)*)? PIPE",
        "PIPE (paramList COMMA?)? (SEMI IDENTIFIER (COMMA IDENTIFIER)*)? PIPE\n    | OROR",
    ),
    # rescue and ensure in a do block and in a do lambda
    # (else only after rescue: the mruby head rejects it with no rescue)
    Change("RubyParser.g4", "KW_DO blockParams? stmtList KW_END", "KW_DO blockParams? doBody KW_END"),
    Change("RubyParser.g4", "| KW_DO stmtList KW_END)", "| KW_DO doBody KW_END)"),
    # A method of an expression (def (o = Object.new).each)
    Change(
        "RubyParser.g4",
        "(KW_SELF DOT | IDENTIFIER DOT | CONSTANT DOT)?",
        "(KW_SELF DOT | IDENTIFIER DOT | CONSTANT DOT | LPAREN expr RPAREN DOT)?",
    ),
    # A class or module name with "::" (class A::B, class ::C)
    Change(
        "RubyParser.g4",
        "KW_CLASS CONSTANT (LT constantPath)? bodyStmt KW_END",
        "KW_CLASS COLON2? constantPath (LT COLON2? constantPath)? bodyStmt KW_END",
    ),
    Change("RubyParser.g4", "KW_MODULE CONSTANT bodyStmt KW_END", "KW_MODULE COLON2? constantPath bodyStmt KW_END"),
    # Rational and imaginary numbers, percent literals, and symbols in quotes
    Change(
        "RubyParser.g4",
        "| REGEX_LIT",
        "| REGEX_LIT\n    | NUM_SUFFIX_LIT\n    | PERCENT_WORDS\n    | PERCENT_STRING\n    | dsymLiteral",
    ),
    # The alias statement, and "expr => pattern" and "expr in pattern" as
    # statements (Ruby rejects them as arguments: p(1 in Integer))
    Change(
        "RubyParser.g4",
        "| exprStmt (stmtModifier)?",
        "| exprStmt ((ARROW | KW_IN) patternTop | stmtModifier)?\n    | KW_ALIAS aliasName aliasName",
    ),
    Change("RubyLexer.g4", "KW_SUPER: 'super';", "KW_SUPER: 'super';\nKW_ALIAS: 'alias';"),
    Change(
        "RubyLexer.g4",
        "DM_KW_SUPER: 'super' -> type(KW_SUPER);",
        "DM_KW_SUPER: 'super' -> type(KW_SUPER);\nDM_KW_ALIAS: 'alias' -> type(KW_ALIAS);",
    ),
    # Symbols: :@a, :@@a, :$a, :'a', :=~, :!~, :===, :+@, :-@ (the same in
    # the code mode), ":a=>" as one token, and :"a" with interpolation
    Change("RubyLexer.g4", "      | ':' OPERATOR_METHOD_NAME", "      | ':' SYMBOL_BODY"),
    Change(
        "RubyLexer.g4",
        "    : '+' | '-' | '*' | '/' | '%' | '**' | '==' | '!=' | '<=>' | '<' | '<='",
        "    : '=~' | '!~' | '===' | '+@' | '-@'\n"
        "    | '+' | '-' | '*' | '/' | '%' | '**' | '==' | '!=' | '<=>' | '<' | '<='",
    ),
    Change(
        "RubyLexer.g4",
        "// ---------- Strings ----------",
        r"""fragment SYMBOL_BODY
    : [A-Za-z_] [A-Za-z0-9_]* [?!=]?
    | OPERATOR_METHOD_NAME
    | '@' '@'? VAR_NAME
    | '$' GVAR_NAME
    | '\'' ('\\' . | ~['\\])* '\''
    ;
SYMBOL_ARROW: ':' [A-Za-z_] [A-Za-z0-9_]* [?!]? '=>';
DSYM_START: ':"' -> pushMode(STR_INTERP_D);
// ---------- Strings ----------""",
    ),
    Change(
        "RubyLexer.g4",
        "DM_SYMBOL: ':' [A-Za-z_] [A-Za-z0-9_]* [?!=]? -> type(SYMBOL);",
        """DM_SYMBOL: ':' SYMBOL_BODY -> type(SYMBOL);
DM_SYMBOL_ARROW: ':' [A-Za-z_] [A-Za-z0-9_]* [?!]? '=>' -> type(SYMBOL_ARROW);
DM_DSYM_START: ':"' -> pushMode(STR_INTERP_D), type(DSYM_START);""",
    ),
    # Rational and imaginary numbers (5r, 1.5r, 3i, 2ri), with no "_" before
    # the suffix or two "_" in a row, which Ruby rejects
    Change(
        "RubyLexer.g4",
        "fragment DIGITS: [0-9] [0-9_]*;",
        "NUM_SUFFIX_LIT: (S_DIGITS ('.' S_DIGITS)? | '0' [xX] S_HEX | '0' [bB] S_BIN | '0' [oO]? S_OCT\n"
        "               | '0' [dD] S_DIGITS) ('r' | 'i' | 'ri');\n"
        "fragment S_DIGITS: [0-9]+ ('_' [0-9]+)*;\n"
        "fragment S_HEX: [0-9a-fA-F]+ ('_' [0-9a-fA-F]+)*;\n"
        "fragment S_OCT: [0-7]+ ('_' [0-7]+)*;\n"
        "fragment S_BIN: [01]+ ('_' [01]+)*;\n"
        "fragment DIGITS: [0-9] [0-9_]*;",
    ),
    Change(
        "RubyLexer.g4",
        "DM_CONSTANT: [A-Z] [A-Za-z0-9_]* -> type(CONSTANT);",
        "DM_NUM_SUFFIX_LIT: (S_DIGITS ('.' S_DIGITS)? | '0' [xX] S_HEX | '0' [bB] S_BIN | '0' [oO]? S_OCT\n"
        "                  | '0' [dD] S_DIGITS) ('r' | 'i' | 'ri') -> type(NUM_SUFFIX_LIT);\n"
        "DM_CONSTANT: [A-Z] [A-Za-z0-9_]* -> type(CONSTANT);",
    ),
    # Percent literals: word and symbol arrays, and strings. The body has no
    # open delimiter (Ruby counts nested pairs) and no lone last backslash
    Change(
        "RubyLexer.g4",
        "PERCENT: '%';",
        r"""PERCENT_WORDS: '%' [wWiI] PERCENT_BODY;
PERCENT_STRING: '%' [qQ] PERCENT_BODY;
fragment PERCENT_BODY
    : '[' ('\\' . | ~[[\]\\])* ']'
    | '(' ('\\' . | ~[()\\])* ')'
    | '{' ('\\' . | ~[{}\\])* '}'
    | '<' ('\\' . | ~[<>\\])* '>'
    ;
PERCENT: '%';""",
    ),
    Change(
        "RubyLexer.g4",
        "DM_PERCENT: '%' -> type(PERCENT);",
        """DM_PERCENT_WORDS: '%' [wWiI] PERCENT_BODY -> type(PERCENT_WORDS);
DM_PERCENT_STRING: '%' [qQ] PERCENT_BODY -> type(PERCENT_STRING);
DM_PERCENT: '%' -> type(PERCENT);""",
    ),
    # A regular expression literal does not start with a space, so that
    # "a / b / c" is two divisions, as in Ruby. A literal of spaces only (/ /)
    # cannot be two divisions
    Change(
        "RubyLexer.g4",
        r"REGEX_LIT: '/' (~[/\r\n\\] | '\\' .)* '/' [a-z]*;",
        r"""REGEX_LIT: '/' ((~[/\r\n\\ \t] | '\\' .) (~[/\r\n\\] | '\\' .)*)? '/' [a-z]*
         | '/' [ \t]+ '/' [a-z]*;""",
    ),
    Change(
        "RubyLexer.g4",
        r"DM_REGEX_LIT: '/' (~[/\r\n\\] | '\\' .)* '/' [a-z]* -> type(REGEX_LIT);",
        r"""DM_REGEX_LIT: ('/' ((~[/\r\n\\ \t] | '\\' .) (~[/\r\n\\] | '\\' .)*)? '/' [a-z]*
             | '/' [ \t]+ '/' [a-z]*) -> type(REGEX_LIT);""",
    ),
    # Comment blocks (=begin ... =end) in both modes
    Change(
        "RubyLexer.g4",
        r"NEWLINE: '\r'? '\n'+;",
        r"""BLOCK_COMMENT: '=begin' ~[\r\n]* '\r'? '\n' (~[\r\n]* '\r'? '\n')*? '=end' ~[\r\n]* -> skip;
NEWLINE: '\r'? '\n'+;""",
    ),
    Change(
        "RubyLexer.g4",
        r"DM_NEWLINE: '\r'? '\n'+ -> type(NEWLINE);",
        r"""DM_BLOCK_COMMENT: '=begin' ~[\r\n]* '\r'? '\n' (~[\r\n]* '\r'? '\n')*? '=end' ~[\r\n]* -> skip;
DM_NEWLINE: '\r'? '\n'+ -> type(NEWLINE);""",
    ),
    # A "#" at the end of a string ("#", "a#")
    Change("RubyLexer.g4", r"""STR_TEXT: (~["\\#] | '#' ~[{"])+;""", r"""STR_TEXT: (~["\\#] | '#' ~[{"])+ | '#';"""),
    # Pattern matching (case/in), from p_top_expr of parse.y of CRuby. The
    # generator writes "Foo ( a )", "A :: B", and "- 1", which Ruby rejects
    # in a pattern, so the patterns have no constant with arguments, no
    # scope, and no negative number. A binding in an alternative is an
    # error, so an alternative has only values.
    Change(
        "RubyParser.g4",
        "    : KW_CASE exprStmt? terminator* whenClause+ (KW_ELSE stmtList)? KW_END",
        "    : KW_CASE exprStmt? terminator* whenClause+ (KW_ELSE stmtList)? KW_END\n"
        "    | KW_CASE exprStmt terminator* inClause+ (KW_ELSE stmtList)? KW_END",
    ),
    Change(
        "RubyParser.g4",
        "// ---------- Control-flow expressions ----------",
        """inClause
    : KW_IN patternTop ((KW_IF | KW_UNLESS) exprStmt)? (KW_THEN | terminator) stmtList
    ;

patternTop
    : patternList
    | patternKwargs
    ;

patternList
    : pattern (COMMA pattern)* (COMMA (patternRest (COMMA pattern)*)?)?
    | patternRest (COMMA pattern)*
    | patternRest (COMMA pattern)+ COMMA patternRest
    ;

patternRest
    : STAR IDENTIFIER?
    ;

patternKwargs
    : patternKw (COMMA NEWLINE* patternKw)* (COMMA NEWLINE* patternKwRest?)?
    | patternKwRest
    ;

patternKw
    : LABEL pattern?
    ;

patternKwRest
    : POW (IDENTIFIER | KW_NIL)?
    ;

pattern
    : patternAlt (ARROW IDENTIFIER)?
    ;

patternAlt
    : patternPrimary
    | patternValue (PIPE patternValue)+
    ;

patternPrimary
    : patternValue
    | IDENTIFIER
    | LBRACK patternList? RBRACK
    | LBRACE NEWLINE* (patternKwargs NEWLINE*)? RBRACE
    | LPAREN pattern RPAREN
    ;

patternValue
    : literal ((DOT2 | DOT3) literal?)?
    | (DOT2 | DOT3) literal
    | CARET (IDENTIFIER | IVAR | CVAR | GVAR)
    | CARET LPAREN expr RPAREN
    | COLON2? CONSTANT
    | KW_NIL
    | KW_SELF
    | KW_TRUE
    | KW_FALSE
    | lambdaLiteral
    ;

// ---------- Control-flow expressions ----------""",
    ),
    # A label is one token ("a:", and "Foo: " with a space, so that "Foo::Bar"
    # stays a scope), as in Ruby: the generator writes "a: 1", not "a : 1",
    # which Ruby rejects. A lowercase name before "::" is one token too, so
    # that "self::X" is not a label
    Change("RubyParser.g4", "| (IDENTIFIER | CONSTANT) COLON expr?", "| (LABEL | CONST_LABEL) expr?", 2),
    Change("RubyParser.g4", "| IDENTIFIER COLON expr?", "| LABEL expr?"),
    Change(
        "RubyLexer.g4",
        "IDENTIFIER: [a-z_] [A-Za-z0-9_]* [?!]?;",
        """LABEL: [a-z_] [A-Za-z0-9_]* ':';
CONST_LABEL: [A-Z] [A-Za-z0-9_]* ':' [ \\t];
IDENT_SCOPE: [a-z_] [A-Za-z0-9_]* '::';
IDENTIFIER: [a-z_] [A-Za-z0-9_]* [?!]?;""",
    ),
    Change(
        "RubyLexer.g4",
        "DM_IDENTIFIER: [a-z_] [A-Za-z0-9_]* [?!]? -> type(IDENTIFIER);",
        """DM_LABEL: [a-z_] [A-Za-z0-9_]* ':' -> type(LABEL);
DM_CONST_LABEL: [A-Z] [A-Za-z0-9_]* ':' [ \\t] -> type(CONST_LABEL);
DM_IDENT_SCOPE: [a-z_] [A-Za-z0-9_]* '::' -> type(IDENT_SCOPE);
DM_IDENTIFIER: [a-z_] [A-Za-z0-9_]* [?!]? -> type(IDENTIFIER);""",
    ),
)

GRAMMARS: dict[str, Grammar] = {
    # No license header and no license statement (grammars-v4 has no
    # repository license). See grammars/g4/ruby/README.md.
    "ruby": Grammar(
        commit="ed7602ed3793c0d64db51c3eec804d0803a0d87a",
        folder="ruby",
        files={
            "RubyLexer.g4": "a7acf738ce75cadd069e13bf38cb7e54cccf09f6009fb51ba49bc6210b3f83b4",
            "RubyParser.g4": "dd6683bcb0d09729fea5b7d47eb4c234200b7ac988c3b53a3223b2b6a09e3033",
        },
        dest="grammars/g4/ruby",
        changes=RUBY_CHANGES,
        changed={
            "RubyLexer.g4": "fb2a27406fcd513dda17fd249736923fbdcdabbdf3fe736a23f6a8dd6469830a",
            "RubyParser.g4": "0a1cb69afa9642118e98f67d22af9921eac0c49ae9a34a4224760a867f6d0c18",
        },
    ),
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _pins(grammar: Grammar, changes: bool) -> dict[str, str]:
    """Return the SHA-256 of each written file: of the changed file if
    `changes` is True and the file has changes, else of the fetched file."""
    if not changes:
        return grammar.files
    return {file: grammar.changed.get(file, digest) for file, digest in grammar.files.items()}


def has_pinned_files(name: str, folder: Path, changes: bool = True) -> bool:
    """Return True if `folder` has each file of the grammar `name` with its
    pinned SHA-256 (with or without the changes)."""
    pins = _pins(GRAMMARS[name], changes)
    return all((folder / file).is_file() and _sha256(folder / file) == digest for file, digest in pins.items())


def apply_changes(grammar: Grammar, data: dict[str, bytes]) -> None:
    """Apply the changes of `grammar` to the file contents in `data`, then
    check the SHA-256 of each changed file.

    The module finds each old text in the fetched file, not in a changed
    file, so the order of the changes has no effect. Stop with a message if
    an old text has one of these problems:

    - it is not in one line;
    - it is not in the fetched file exactly `count` times;
    - it overlaps another old text.
    """
    places: dict[str, list[tuple[int, int, Change]]] = {}
    for change in grammar.changes:
        where = f"{grammar.folder}/{change.file}"
        if "\n" in change.old:
            raise SystemExit(f"[-] {where}: the old text {change.old!r} is not in one line")
        text = data[change.file].decode()
        count = text.count(change.old)
        if count != change.count:
            want = "1 time" if change.count == 1 else f"{change.count} times"
            raise SystemExit(f"[-] {where}: the old text {change.old!r} is there {count} times, not {want}")
        # The places of str.count, which do not overlap
        stop = 0
        for _ in range(count):
            start = text.index(change.old, stop)
            stop = start + len(change.old)
            places.setdefault(change.file, []).append((start, stop, change))
    for file, found in sorted(places.items()):
        text = data[file].decode()
        found.sort(key=lambda place: place[0])
        parts: list[str] = []
        end = 0
        before: Change | None = None
        for start, stop, change in found:
            if before is not None and start < end:
                raise SystemExit(
                    f"[-] {grammar.folder}/{file}: the old texts {before.old!r} and {change.old!r} overlap"
                )
            parts += [text[end:start], change.new]
            end, before = stop, change
        parts.append(text[end:])
        data[file] = "".join(parts).encode()
        actual = hashlib.sha256(data[file]).hexdigest()
        digest = grammar.changed.get(file)
        if actual != digest:
            raise SystemExit(
                f"[-] {grammar.folder}/{file}: after the changes, the SHA-256 is {actual}, not the pinned {digest}"
            )


def fetch(name: str, dest: Path, changes: bool = True) -> list[Path]:
    """Write the files of the grammar `name` to `dest`. Return their paths.

    Stop with a message if a file is missing upstream or has another
    SHA-256 than the pin. Then no file changes. If `changes` is True, apply
    the changes of the grammar after the check (see apply_changes).
    """
    grammar = GRAMMARS[name]
    paths = [dest / file for file in grammar.files]
    if has_pinned_files(name, dest, changes):
        return paths
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp) / "grammars-v4"
        fetch_repo(GRAMMARS_V4, grammar.commit, [grammar.folder], work)
        data = {}
        for file, digest in grammar.files.items():
            source = work / grammar.folder / file
            if not source.is_file():
                raise SystemExit(f"[-] {GRAMMARS_V4} at {grammar.commit}: missing file {grammar.folder}/{file}")
            actual = _sha256(source)
            if actual != digest:
                raise SystemExit(f"[-] {grammar.folder}/{file}: the SHA-256 is {actual}, not the pinned {digest}")
            data[file] = source.read_bytes()
    if changes:
        apply_changes(grammar, data)
    dest.mkdir(parents=True, exist_ok=True)
    for path in paths:
        part = path.with_name(path.name + ".part")
        part.write_bytes(data[path.name])
        part.replace(path)
    return paths


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("name", choices=sorted(GRAMMARS), help="the grammar")
    parser.add_argument("--dest", type=Path, help="the folder of the files (default: the folder of the grammar)")
    parser.add_argument("--no-changes", action="store_true", help="write the fetched files with no change")
    args = parser.parse_args(argv)
    dest = args.dest if args.dest is not None else Path(GRAMMARS[args.name].dest)
    for path in fetch(args.name, dest, changes=not args.no_changes):
        print(f"[+] {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
