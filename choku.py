#!/usr/bin/env python3
"""
直 (Choku) — 直感的に分かるプログラミング言語 v0.1

特徴:
  - 日本語キーワードと英語キーワードを混在可能
  - インデントベース、中括弧/セミコロンなし
  - エラーメッセージが「何が間違ってて、どう直すか」を日本語で説明
  - 文章のように読める制御フロー

Usage:
    python choku.py run examples/hello.cho     # ファイル実行
    python choku.py                            # REPL
"""
import sys, re, os
from pathlib import Path
from typing import Any

# ────────────────────────────────────────────────────────────────────
# KEYWORDS (バイリンガル)
# ────────────────────────────────────────────────────────────────────
KEYWORDS = {
    # 制御フロー
    "もし": "IF", "if": "IF",
    "ならば": "THEN", "なら": "THEN", "then": "THEN",
    "そうでなければ": "ELSE", "でなければ": "ELSE", "else": "ELSE",
    "そうでなくもし": "ELIF", "elif": "ELIF",
    "の間": "WHILE", "の限り": "WHILE", "while": "WHILE",
    "それぞれ": "EACH", "について": "ABOUT", "in": "IN", "for": "FOR",
    "から": "FROM", "まで": "TO", "to": "TO",
    "返す": "RETURN", "return": "RETURN",
    "止める": "BREAK", "break": "BREAK",
    "続ける": "CONTINUE", "continue": "CONTINUE",
    # モジュール
    "使う": "IMPORT", "import": "IMPORT", "として": "AS", "as": "AS",
    # エラー処理
    "試す": "TRY", "try": "TRY",
    "失敗したら": "CATCH", "catch": "CATCH", "except": "CATCH",
    "投げる": "THROW", "throw": "THROW", "raise": "THROW",
    # 演算子の自然語
    "が": "EQ_SOFT", "は": "EQ_SOFT",
    "以上": "GE_SOFT", "以下": "LE_SOFT",
    "より大きい": "GT_SOFT", "より小さい": "LT_SOFT",
    "等しい": "EQ_WORD",
    "そして": "AND", "かつ": "AND", "and": "AND",
    "または": "OR", "or": "OR",
    "ではない": "NOT_SOFT", "not": "NOT",
    # 定義
    "関数": "DEF", "func": "DEF", "def": "DEF",
    "を": "PARTICLE_O",
    "で": "PARTICLE_DE",
    # ビルトイン (関数として扱う)
    # IO
    "表示": "PRINT", "print": "PRINT",
    # 真偽値
    "真": "TRUE", "true": "TRUE",
    "偽": "FALSE", "false": "FALSE",
    "無": "NIL", "nil": "NIL", "なし": "NIL", "none": "NIL",
    # その他
    "数えて": "RANGE_HINT",
    "それ": "IT",
}

# 数値比較を自然語に
COMPARATORS = {
    "GE_SOFT": ">=",
    "LE_SOFT": "<=",
    "GT_SOFT": ">",
    "LT_SOFT": "<",
    "EQ_WORD": "==",
    "EQ_SOFT": "==",  # 「が」も等しいで扱う場合あり
}

# ────────────────────────────────────────────────────────────────────
# LEXER
# ────────────────────────────────────────────────────────────────────
class Tok:
    __slots__ = ("kind", "value", "line", "col")
    def __init__(self, kind, value, line, col):
        self.kind, self.value, self.line, self.col = kind, value, line, col
    def __repr__(self): return f"Tok({self.kind}, {self.value!r}, L{self.line})"

def lex(source: str) -> list[Tok]:
    tokens = []
    # Pre-tokenize lines to handle indent/dedent
    lines = source.split("\n")
    indent_stack = [0]

    for lineno, raw in enumerate(lines, start=1):
        # Skip blank / comment-only lines for indentation tracking
        stripped = raw.split("#", 1)[0].rstrip()
        if not stripped:
            continue

        # measure indent (spaces only; tabs treated as 4)
        spaces = 0
        for ch in raw:
            if ch == " ": spaces += 1
            elif ch == "\t": spaces += 4
            else: break

        # emit INDENT/DEDENT
        if spaces > indent_stack[-1]:
            indent_stack.append(spaces)
            tokens.append(Tok("INDENT", spaces, lineno, 0))
        while spaces < indent_stack[-1]:
            indent_stack.pop()
            tokens.append(Tok("DEDENT", spaces, lineno, 0))

        # tokenize the line content
        i = 0
        line = stripped
        col = spaces
        while i < len(line):
            c = line[i]
            # whitespace
            if c == " " or c == "\t":
                i += 1; col += 1; continue
            # comment
            if c == "#":
                break
            # string
            if c in ('"', "'"):
                quote = c
                j = i + 1
                buf = []
                while j < len(line) and line[j] != quote:
                    if line[j] == "\\" and j + 1 < len(line):
                        esc = line[j+1]
                        buf.append({"n":"\n","t":"\t","\\":"\\","'":"'",'"':'"'}.get(esc, esc))
                        j += 2
                    else:
                        buf.append(line[j]); j += 1
                if j >= len(line):
                    raise ChokuError("文字列が閉じてません", lineno, col,
                        hint='例: "hello" のように " で囲んでください')
                tokens.append(Tok("STRING", "".join(buf), lineno, col))
                i = j + 1; col += (j - i + 2); continue
            # number
            if c.isdigit() or (c == "." and i+1 < len(line) and line[i+1].isdigit()):
                m = re.match(r"\d+(\.\d+)?", line[i:])
                num = m.group(0)
                val = float(num) if "." in num else int(num)
                tokens.append(Tok("NUMBER", val, lineno, col))
                i += len(num); col += len(num); continue
            # operators (multi-char first)
            for op in ("==", "!=", "<=", ">=", "->"):
                if line[i:i+len(op)] == op:
                    tokens.append(Tok("OP", op, lineno, col))
                    i += len(op); col += len(op); break
            else:
                if c in "+-*/%=<>(),:[]{}.":
                    tokens.append(Tok("OP", c, lineno, col))
                    i += 1; col += 1; continue
                # identifier or keyword (Japanese or ASCII)
                m = re.match(r"[A-Za-z_぀-ヿ一-鿿ー][A-Za-z0-9_぀-ヿ一-鿿ー]*", line[i:])
                if m:
                    word = m.group(0)
                    if word in KEYWORDS:
                        kw = KEYWORDS[word]
                        tokens.append(Tok(kw, word, lineno, col))
                    else:
                        tokens.append(Tok("NAME", word, lineno, col))
                    i += len(word); col += len(word); continue
                # unknown
                raise ChokuError(f"分からない文字: {c!r}", lineno, col,
                    hint="数字・文字列・名前・演算子のどれかが必要です")
        tokens.append(Tok("NEWLINE", "\n", lineno, col))

    # close any open indents
    while len(indent_stack) > 1:
        indent_stack.pop()
        tokens.append(Tok("DEDENT", 0, len(lines), 0))
    tokens.append(Tok("EOF", None, len(lines), 0))
    return tokens


# ────────────────────────────────────────────────────────────────────
# ERROR
# ────────────────────────────────────────────────────────────────────
class ChokuError(Exception):
    def __init__(self, msg, line=0, col=0, hint=""):
        self.msg, self.line, self.col, self.hint = msg, line, col, hint
        super().__init__(msg)
    def show(self, source=""):
        out = []
        out.append(f"\033[31m✗ {self.line}行目: {self.msg}\033[0m")
        if source:
            lines = source.split("\n")
            if 0 < self.line <= len(lines):
                out.append(f"  \033[2m{self.line:4d} │\033[0m {lines[self.line-1]}")
                if self.col:
                    out.append(f"       \033[2m│\033[0m {' '*self.col}\033[33m▲\033[0m")
        if self.hint:
            out.append(f"  \033[36mヒント:\033[0m {self.hint}")
        return "\n".join(out)


# ────────────────────────────────────────────────────────────────────
# AST nodes (simple namedtuple-ish)
# ────────────────────────────────────────────────────────────────────
class N:
    def __init__(self, kind, **kw):
        self.kind = kind
        for k, v in kw.items(): setattr(self, k, v)
    def __repr__(self):
        return f"N({self.kind}, {self.__dict__})"


# ────────────────────────────────────────────────────────────────────
# PARSER (recursive descent)
# ────────────────────────────────────────────────────────────────────
class Parser:
    def __init__(self, tokens):
        self.toks = tokens; self.p = 0

    # helpers
    def peek(self, off=0): return self.toks[self.p + off]
    def eat(self, kind=None):
        t = self.toks[self.p]
        if kind and t.kind != kind:
            raise ChokuError(
                f"{self._hr(kind)} が必要ですが、{self._hr(t.kind, t.value)} が見つかりました",
                t.line, t.col,
                hint=f"おそらく {self._hr(kind)} を書き忘れています"
            )
        self.p += 1
        return t
    def maybe(self, kind):
        if self.toks[self.p].kind == kind:
            return self.eat(kind)
        return None
    def _hr(self, kind, value=None):
        readable = {
            "NEWLINE": "改行", "INDENT": "字下げ", "DEDENT": "字下げ解除",
            "EOF": "ファイル終端", "OP": "記号", "NAME": "名前",
            "NUMBER": "数値", "STRING": "文字列",
            "IF": "「もし」", "THEN": "「ならば」", "ELSE": "「そうでなければ」",
            "DEF": "「関数」", "RETURN": "「返す」",
            "PRINT": "「表示」", "WHILE": "「の間/while」",
            "FROM": "「から」", "TO": "「まで」",
            "EACH": "「それぞれ」", "ABOUT": "「について」",
            "TRUE": "「真」", "FALSE": "「偽」", "NIL": "「無」",
        }
        return readable.get(kind, f"{kind}({value!r})" if value else kind)

    # entry
    def parse(self):
        stmts = []
        while self.peek().kind != "EOF":
            if self.maybe("NEWLINE"): continue
            stmts.append(self.statement())
        return N("Block", stmts=stmts)

    def block(self):
        # expects INDENT ... DEDENT
        self.eat("INDENT")
        stmts = []
        while self.peek().kind not in ("DEDENT", "EOF"):
            if self.maybe("NEWLINE"): continue
            stmts.append(self.statement())
        self.maybe("DEDENT")
        return N("Block", stmts=stmts)

    def statement(self):
        t = self.peek()
        if t.kind == "IF":      return self.if_stmt()
        if t.kind == "WHILE":   return self.while_stmt()
        if t.kind == "FOR":     return self.for_stmt()
        if t.kind == "DEF":     return self.def_stmt()
        if t.kind == "TRY":     return self.try_stmt()
        if t.kind == "IMPORT":  return self.import_stmt()
        if t.kind == "THROW":
            self.eat(); v = self.expr(); self.maybe("NEWLINE")
            return N("Throw", value=v)
        if t.kind == "RETURN":
            self.eat(); val = None
            if self.peek().kind not in ("NEWLINE", "EOF", "DEDENT"):
                val = self.expr()
            self.maybe("NEWLINE")
            return N("Return", value=val)
        if t.kind == "BREAK":
            self.eat(); self.maybe("NEWLINE")
            return N("Break")
        if t.kind == "CONTINUE":
            self.eat(); self.maybe("NEWLINE")
            return N("Continue")
        if t.kind == "PRINT":   return self.print_stmt()
        # X から Y まで: pattern (range loop)
        if t.kind == "NUMBER" and self.peek(1).kind == "FROM":
            return self.range_loop()
        # assignment or expression
        return self.expr_or_assign()

    def print_stmt(self):
        self.eat("PRINT")
        # accept optional 「を」 particle: "表示 X を" or "表示 X"
        val = self.expr()
        self.maybe("PARTICLE_O")
        self.maybe("NEWLINE")
        return N("Print", value=val)

    def if_stmt(self):
        # accept IF or ELIF (for chained 「そうでなくもし」)
        if self.peek().kind == "ELIF":
            self.eat("ELIF")
        else:
            self.eat("IF")
        cond = self.expr()
        self.maybe("THEN")
        self.eat("OP")  # :
        self.maybe("NEWLINE")
        then_blk = self.block()
        else_blk = None
        if self.peek().kind == "ELIF":
            else_blk = N("Block", stmts=[self.if_stmt()])
        elif self.maybe("ELSE"):
            self.eat("OP")  # :
            self.maybe("NEWLINE")
            else_blk = self.block()
        return N("If", cond=cond, then=then_blk, otherwise=else_blk)

    def while_stmt(self):
        self.eat("WHILE")
        cond = self.expr()
        self.eat("OP")  # :
        self.maybe("NEWLINE")
        body = self.block()
        return N("While", cond=cond, body=body)

    def for_stmt(self):
        self.eat("FOR")
        var = self.eat("NAME").value
        self.eat("IN")
        iterable = self.expr()
        self.eat("OP")  # :
        self.maybe("NEWLINE")
        body = self.block()
        return N("For", var=var, iter=iterable, body=body)

    def range_loop(self):
        # syntax: <num> から <num> まで [数えて]:
        start = self.expr()
        self.eat("FROM")
        end = self.expr()
        self.eat("TO")
        self.maybe("RANGE_HINT")
        self.eat("OP")  # :
        self.maybe("NEWLINE")
        body = self.block()
        return N("Range", start=start, end=end, body=body)

    def def_stmt(self):
        self.eat("DEF")
        name = self.eat("NAME").value
        self.eat("OP")  # (
        params = []
        if self.peek().value != ")":
            params.append(self.eat("NAME").value)
            while self.peek().value == ",":
                self.eat("OP")
                params.append(self.eat("NAME").value)
        self.eat("OP")  # )
        self.eat("OP")  # :
        self.maybe("NEWLINE")
        body = self.block()
        return N("Def", name=name, params=params, body=body)

    def try_stmt(self):
        self.eat("TRY")
        self.eat("OP")  # :
        self.maybe("NEWLINE")
        try_body = self.block()
        err_name = "エラー"
        catch_body = None
        if self.maybe("CATCH"):
            if self.peek().kind == "NAME":
                err_name = self.eat("NAME").value
            self.eat("OP")  # :
            self.maybe("NEWLINE")
            catch_body = self.block()
        return N("Try", try_body=try_body, err_name=err_name, catch_body=catch_body)

    def import_stmt(self):
        self.eat("IMPORT")
        # accepts: 使う "path/to/file" [として name]
        path = self.eat("STRING").value
        alias = None
        if self.maybe("AS"):
            alias = self.eat("NAME").value
        self.maybe("NEWLINE")
        return N("Import", path=path, alias=alias)

    def expr_or_assign(self):
        e = self.expr()
        if self.peek().kind == "OP" and self.peek().value == "=":
            self.eat()
            value = self.expr()
            self.maybe("NEWLINE")
            if e.kind == "Name":
                return N("Assign", target=e.name, value=value)
            if e.kind == "Index":
                return N("IndexSet", target=e.target, index=e.index, value=value)
            raise ChokuError("代入できる場所ではありません", self.peek().line, self.peek().col,
                hint='例: x = 5 や  リスト[0] = 5 のような形にしてください')
        self.maybe("NEWLINE")
        return N("ExprStmt", value=e)

    # expression precedence: or > and > not > compare > add > mul > unary > call > atom
    def expr(self): return self.expr_or()
    def expr_or(self):
        left = self.expr_and()
        while self.peek().kind == "OR":
            self.eat()
            right = self.expr_and()
            left = N("BinOp", op="or", left=left, right=right)
        return left
    def expr_and(self):
        left = self.expr_not()
        while self.peek().kind == "AND":
            self.eat()
            right = self.expr_not()
            left = N("BinOp", op="and", left=left, right=right)
        return left
    def expr_not(self):
        if self.peek().kind in ("NOT", "NOT_SOFT"):
            self.eat()
            return N("UnaryOp", op="not", operand=self.expr_not())
        return self.expr_cmp()
    def expr_cmp(self):
        left = self.expr_add()
        # support: "が X 以上" pattern → emit comparison
        if self.peek().kind == "EQ_SOFT":
            self.eat()  # 「が」 or 「は」
            # peek for natural comparator first
            if self.peek().kind in COMPARATORS:
                op_kind = self.eat().kind
                right = self.expr_add()
                return N("BinOp", op=COMPARATORS[op_kind], left=left, right=right)
            # otherwise it's equality: "x が 5"
            right = self.expr_add()
            # check trailing soft comparator
            if self.peek().kind in COMPARATORS:
                op_kind = self.eat().kind
                # form: "x が 5 以上" — really means x >= 5
                # right we just parsed becomes the actual rhs
                return N("BinOp", op=COMPARATORS[op_kind], left=left, right=right)
            return N("BinOp", op="==", left=left, right=right)
        while self.peek().kind == "OP" and self.peek().value in ("==", "!=", "<", ">", "<=", ">="):
            op = self.eat().value
            right = self.expr_add()
            left = N("BinOp", op=op, left=left, right=right)
        return left
    def expr_add(self):
        left = self.expr_mul()
        while self.peek().kind == "OP" and self.peek().value in ("+", "-"):
            op = self.eat().value
            right = self.expr_mul()
            left = N("BinOp", op=op, left=left, right=right)
        return left
    def expr_mul(self):
        left = self.expr_unary()
        while self.peek().kind == "OP" and self.peek().value in ("*", "/", "%"):
            op = self.eat().value
            right = self.expr_unary()
            left = N("BinOp", op=op, left=left, right=right)
        return left
    def expr_unary(self):
        if self.peek().kind == "OP" and self.peek().value == "-":
            self.eat()
            return N("UnaryOp", op="-", operand=self.expr_unary())
        return self.expr_call()
    def expr_call(self):
        e = self.atom()
        while True:
            if self.peek().kind == "OP" and self.peek().value == "(":
                self.eat()
                args = []
                if self.peek().value != ")":
                    args.append(self.expr())
                    while self.peek().value == ",":
                        self.eat()
                        args.append(self.expr())
                self.eat("OP")  # )
                e = N("Call", func=e, args=args)
            elif self.peek().kind == "OP" and self.peek().value == "[":
                self.eat()
                idx = self.expr()
                self.eat("OP")  # ]
                e = N("Index", target=e, index=idx)
            else:
                break
        return e
    def atom(self):
        t = self.peek()
        if t.kind == "NUMBER":   self.eat(); return N("Num", value=t.value)
        if t.kind == "STRING":   self.eat(); return N("Str", value=t.value)
        if t.kind == "TRUE":     self.eat(); return N("Bool", value=True)
        if t.kind == "FALSE":    self.eat(); return N("Bool", value=False)
        if t.kind == "NIL":      self.eat(); return N("Nil")
        if t.kind == "IT":       self.eat(); return N("Name", name="それ")
        if t.kind == "NAME":     self.eat(); return N("Name", name=t.value)
        if t.kind == "OP" and t.value == "(":
            self.eat()
            e = self.expr()
            self.eat("OP")
            return e
        if t.kind == "OP" and t.value == "[":
            self.eat()
            items = []
            if self.peek().value != "]":
                items.append(self.expr())
                while self.peek().value == ",":
                    self.eat()
                    items.append(self.expr())
            self.eat("OP")
            return N("List", items=items)
        if t.kind == "OP" and t.value == "{":
            # dict literal: {key: value, key: value}
            self.eat()
            pairs = []
            if self.peek().value != "}":
                k = self.expr()
                self.eat("OP")  # :
                v = self.expr()
                pairs.append((k, v))
                while self.peek().value == ",":
                    self.eat()
                    k = self.expr()
                    self.eat("OP")  # :
                    v = self.expr()
                    pairs.append((k, v))
            # expect closing }
            if self.peek().value != "}":
                raise ChokuError("辞書が閉じてません", self.peek().line, self.peek().col,
                    hint="} を書いてください")
            self.eat()
            return N("Dict", pairs=pairs)
        raise ChokuError(f"何か変です: {self._hr(t.kind, t.value)}", t.line, t.col,
            hint="この場所には値（数値・文字列・名前など）が必要です")


# ────────────────────────────────────────────────────────────────────
# EVALUATOR
# ────────────────────────────────────────────────────────────────────
class Return(Exception):
    def __init__(self, value): self.value = value
class BreakSig(Exception): pass
class ContinueSig(Exception): pass

class Env:
    def __init__(self, parent=None):
        self.vars = {}; self.parent = parent
    def get(self, name):
        if name in self.vars: return self.vars[name]
        if self.parent: return self.parent.get(name)
        raise ChokuError(f"{name!r} という名前は知りません",
            hint=f'前のどこかで「{name} = 何か」と書く必要があります')
    def set(self, name, value):
        # if already defined in parent, update there
        env = self
        while env:
            if name in env.vars:
                env.vars[name] = value; return
            env = env.parent
        self.vars[name] = value
    def define(self, name, value):
        self.vars[name] = value

def to_str(v):
    if v is True: return "真"
    if v is False: return "偽"
    if v is None: return "無"
    if isinstance(v, list): return "[" + ", ".join(to_str(x) for x in v) + "]"
    return str(v)

def truthy(v):
    return bool(v) and v is not None

def evaluate(node, env):
    k = node.kind
    if k == "Block":
        last = None
        for s in node.stmts:
            last = evaluate(s, env)
        return last
    if k == "Num":   return node.value
    if k == "Str":   return node.value
    if k == "Bool":  return node.value
    if k == "Nil":   return None
    if k == "Name":  return env.get(node.name)
    if k == "List":  return [evaluate(x, env) for x in node.items]
    if k == "Dict":
        return {evaluate(k_, env): evaluate(v_, env) for k_, v_ in node.pairs}
    if k == "Index":
        t = evaluate(node.target, env)
        i = evaluate(node.index, env)
        if isinstance(t, dict):
            if i in t: return t[i]
            raise ChokuError(f"鍵 {to_str(i)} は辞書にありません",
                hint=f"使える鍵: {', '.join(to_str(k) for k in list(t.keys())[:5])}")
        if isinstance(t, (list, str)):
            if isinstance(i, int) and 0 <= i < len(t):
                return t[i]
            raise ChokuError(f"{i} 番目は範囲外です",
                hint=f"0 から {len(t)-1} までの番号を使ってください")
        raise ChokuError(f"このものは番号で参照できません: {to_str(t)}")
    if k == "Assign":
        v = evaluate(node.value, env)
        env.set(node.target, v)
        return v
    if k == "IndexSet":
        target = evaluate(node.target, env)
        idx = evaluate(node.index, env)
        val = evaluate(node.value, env)
        try:
            target[idx] = val
        except Exception as e:
            raise ChokuError(f"{idx} 番に代入できません",
                hint="リストか辞書の正しい位置を指定してください")
        return val
    if k == "ExprStmt":
        return evaluate(node.value, env)
    if k == "Print":
        v = evaluate(node.value, env)
        print(to_str(v))
        return v
    if k == "If":
        if truthy(evaluate(node.cond, env)):
            return evaluate(node.then, env)
        elif node.otherwise:
            return evaluate(node.otherwise, env)
        return None
    if k == "While":
        last = None
        while truthy(evaluate(node.cond, env)):
            try:
                last = evaluate(node.body, env)
            except BreakSig: break
            except ContinueSig: continue
        return last
    if k == "For":
        it = evaluate(node.iter, env)
        if not hasattr(it, "__iter__"):
            raise ChokuError(f"{to_str(it)} は繰り返せません",
                hint="リスト [a, b, c] や 1 から N まで で繰り返してください")
        last = None
        for v in it:
            env.define(node.var, v)
            env.define("それ", v)
            try: last = evaluate(node.body, env)
            except BreakSig: break
            except ContinueSig: continue
        return last
    if k == "Range":
        a = evaluate(node.start, env); b = evaluate(node.end, env)
        if not isinstance(a, int) or not isinstance(b, int):
            raise ChokuError("「から」「まで」には整数が必要です",
                hint="例: 1 から 10 まで")
        last = None
        step = 1 if b >= a else -1
        for n in range(a, b + step, step):
            env.define("数", n); env.define("それ", n)
            try: last = evaluate(node.body, env)
            except BreakSig: break
            except ContinueSig: continue
        return last
    if k == "Def":
        env.define(node.name, ("func", node.params, node.body, env))
        return None
    if k == "Call":
        func = evaluate(node.func, env)
        args = [evaluate(a, env) for a in node.args]
        if isinstance(func, tuple) and func[0] == "func":
            _, params, body, captured = func
            if len(params) != len(args):
                raise ChokuError(f"引数の数が違います: {len(params)}個 必要ですが {len(args)}個 渡されました",
                    hint=f"必要な引数: {', '.join(params)}")
            new_env = Env(captured)
            for p, v in zip(params, args):
                new_env.define(p, v)
            try:
                return evaluate(body, new_env)
            except Return as r:
                return r.value
        if callable(func):
            return func(*args)
        raise ChokuError(f"これは関数ではありません: {to_str(func)}")
    if k == "Return":
        v = evaluate(node.value, env) if node.value else None
        raise Return(v)
    if k == "Break":    raise BreakSig()
    if k == "Continue": raise ContinueSig()
    if k == "Try":
        try:
            return evaluate(node.try_body, env)
        except ChokuError as e:
            if not node.catch_body:
                raise
            new_env = Env(env)
            new_env.define(node.err_name, e.msg)
            return evaluate(node.catch_body, new_env)
        except Exception as e:
            if not node.catch_body:
                raise ChokuError(str(e))
            new_env = Env(env)
            new_env.define(node.err_name, str(e))
            return evaluate(node.catch_body, new_env)
    if k == "Throw":
        v = evaluate(node.value, env)
        raise ChokuError(str(v))
    if k == "Import":
        path = node.path
        if not path.endswith(".cho"):
            path = path + ".cho"
        # search relative to current dir then ROOT/stdlib
        candidates = [Path.cwd() / path,
                      Path(__file__).parent / "stdlib" / path]
        found = None
        for c in candidates:
            if c.is_file(): found = c; break
        if not found:
            raise ChokuError(f"モジュール {node.path} が見つかりません",
                hint=f"探した場所: {', '.join(str(c) for c in candidates)}")
        mod_env = Env(make_globals())
        src = found.read_text(encoding="utf-8")
        evaluate(Parser(lex(src)).parse(), mod_env)
        ns = mod_env.vars
        if node.alias:
            env.define(node.alias, ns)
        else:
            for name, val in ns.items():
                env.define(name, val)
        return None
    if k == "BinOp":
        op = node.op
        if op == "and": return evaluate(node.left, env) and evaluate(node.right, env)
        if op == "or":  return evaluate(node.left, env) or  evaluate(node.right, env)
        l = evaluate(node.left, env); r = evaluate(node.right, env)
        try:
            if op == "+":
                if isinstance(l, str) or isinstance(r, str):
                    return to_str(l) + to_str(r)
                return l + r
            if op == "-":  return l - r
            if op == "*":  return l * r
            if op == "/":  return l / r if r else (_ for _ in ()).throw(ChokuError("0で割れません"))
            if op == "%":  return l % r
            if op == "==": return l == r
            if op == "!=": return l != r
            if op == "<":  return l < r
            if op == ">":  return l > r
            if op == "<=": return l <= r
            if op == ">=": return l >= r
        except ChokuError: raise
        except Exception as e:
            raise ChokuError(f"{to_str(l)} と {to_str(r)} で {op} はできません",
                hint=f"同じ種類のもの同士でしてください")
    if k == "UnaryOp":
        v = evaluate(node.operand, env)
        if node.op == "-":   return -v
        if node.op == "not": return not v
    raise ChokuError(f"未対応: {k}")


# ────────────────────────────────────────────────────────────────────
# BUILTINS
# ────────────────────────────────────────────────────────────────────
def make_globals():
    import random as _r, time as _t, math as _m, os as _os
    g = Env()
    # 型変換
    g.define("文字列", str);    g.define("str",   str)
    g.define("整数",   int);    g.define("int",   int)
    g.define("小数",   float);  g.define("float", float)
    g.define("リスト", lambda *args: list(args)); g.define("list", list)
    # 入出力
    g.define("尋ねる", lambda prompt="": input(prompt))
    g.define("input",  lambda prompt="": input(prompt))
    g.define("画面消去", lambda: _os.system("clear" if _os.name != "nt" else "cls"))
    g.define("clear",    lambda: _os.system("clear" if _os.name != "nt" else "cls"))
    # 乱数
    g.define("乱数", lambda a=0, b=100: _r.randint(int(a), int(b)))
    g.define("random", lambda a=0, b=100: _r.randint(int(a), int(b)))
    g.define("選ぶ", lambda lst: _r.choice(lst))
    g.define("choice", lambda lst: _r.choice(lst))
    g.define("混ぜる", lambda lst: _r.sample(lst, len(lst)))
    g.define("shuffle", lambda lst: _r.sample(lst, len(lst)))
    # 時間
    g.define("待つ", lambda s: _t.sleep(float(s)))
    g.define("sleep", lambda s: _t.sleep(float(s)))
    g.define("今", lambda: _t.time())
    g.define("now", lambda: _t.time())
    # 数学
    g.define("長さ", len);  g.define("len", len)
    g.define("平方根", _m.sqrt); g.define("sqrt", _m.sqrt)
    g.define("絶対値", abs);     g.define("abs", abs)
    g.define("最大", max);       g.define("max", max)
    g.define("最小", min);       g.define("min", min)
    g.define("切り捨て", int);   g.define("floor", _m.floor)
    g.define("丸め", round);     g.define("round", round)
    g.define("円周率", _m.pi);   g.define("pi", _m.pi)
    # リスト操作
    def _append(lst, x): lst.append(x); return lst
    def _remove(lst, x): lst.remove(x); return lst
    def _pop(lst, i=-1): return lst.pop(int(i))
    g.define("追加", _append); g.define("append", _append)
    g.define("削除", _remove); g.define("remove", _remove)
    g.define("取出", _pop);    g.define("pop",    _pop)
    g.define("含む", lambda lst, x: x in lst); g.define("contains", lambda l,x: x in l)
    g.define("逆順", lambda lst: list(reversed(lst))); g.define("reverse", lambda l: list(reversed(l)))
    g.define("並べる", lambda lst: sorted(lst));       g.define("sort", sorted)
    g.define("合計", sum);       g.define("sum", sum)
    # 文字列操作
    g.define("分割", lambda s, sep=" ": s.split(sep)); g.define("split", lambda s, sep=" ": s.split(sep))
    g.define("結合", lambda lst, sep="": sep.join(str(x) for x in lst))
    g.define("join", lambda lst, sep="": sep.join(str(x) for x in lst))
    g.define("大文字", lambda s: s.upper()); g.define("upper", lambda s: s.upper())
    g.define("小文字", lambda s: s.lower()); g.define("lower", lambda s: s.lower())
    g.define("置換", lambda s, a, b: s.replace(a, b)); g.define("replace", lambda s,a,b: s.replace(a,b))
    g.define("含むか", lambda s, sub: sub in s); g.define("startswith", lambda s, p: s.startswith(p))
    g.define("空白除去", lambda s: s.strip()); g.define("strip", lambda s: s.strip())
    # 辞書操作
    g.define("鍵一覧", lambda d: list(d.keys()));  g.define("keys",   lambda d: list(d.keys()))
    g.define("値一覧", lambda d: list(d.values()));g.define("values", lambda d: list(d.values()))
    g.define("項目一覧", lambda d: list(d.items())); g.define("items", lambda d: list(d.items()))
    # ファイルI/O
    def _read(path):
        return Path(path).read_text(encoding="utf-8")
    def _write(path, content):
        Path(path).write_text(content, encoding="utf-8")
        return True
    def _append_file(path, content):
        with open(path, "a", encoding="utf-8") as f:
            f.write(content)
        return True
    g.define("読む", _read); g.define("read_file", _read)
    g.define("書く", _write); g.define("write_file", _write)
    g.define("追記", _append_file); g.define("append_file", _append_file)
    g.define("ファイル存在", lambda p: Path(p).exists())
    g.define("file_exists", lambda p: Path(p).exists())
    # JSON
    import json as _json
    g.define("JSON解析", _json.loads); g.define("json_parse", _json.loads)
    g.define("JSON化",   _json.dumps); g.define("json_stringify", _json.dumps)
    # 型判定
    g.define("型", lambda x: type(x).__name__)
    g.define("type", lambda x: type(x).__name__)
    return g


# ────────────────────────────────────────────────────────────────────
# CLI
# ────────────────────────────────────────────────────────────────────
def run(source: str, env=None):
    if env is None:
        env = make_globals()
    try:
        toks = lex(source)
        ast = Parser(toks).parse()
        evaluate(ast, env)
    except ChokuError as e:
        print(e.show(source), file=sys.stderr)
        return 1
    return 0

def repl():
    env = make_globals()
    print("\033[36m直 (Choku) v0.1\033[0m — 終了は Ctrl+D")
    buf = []
    while True:
        try:
            line = input("\033[2m直>\033[0m " if not buf else "\033[2m..>\033[0m ")
        except (EOFError, KeyboardInterrupt):
            print("\nまた今度"); break
        if line.endswith(":") or buf:
            buf.append(line)
            if line.strip() == "":
                src = "\n".join(buf); buf = []
                run(src, env)
        else:
            run(line, env)

def main():
    if len(sys.argv) < 2:
        repl(); return
    cmd = sys.argv[1]
    if cmd == "run" and len(sys.argv) >= 3:
        path = sys.argv[2]
        if not os.path.isfile(path):
            print(f"✗ ファイルが見つかりません: {path}", file=sys.stderr)
            sys.exit(1)
        sys.exit(run(Path(path).read_text(encoding="utf-8")))
    if cmd in ("-h", "--help", "help"):
        print(__doc__); return
    # treat first arg as inline source
    sys.exit(run(" ".join(sys.argv[1:])))

if __name__ == "__main__":
    main()
