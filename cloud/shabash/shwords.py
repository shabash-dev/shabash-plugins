"""A shell command's words as shlex reads them, in one pass.

shlex builds each word one character at a time on an attribute (`self.token += nextchar`), which Python can't extend in
place: each character copies the word so far, so a long word costs its length squared (0.75 s for 160,000 characters,
a pasted key or a base64 blob, inside a hook with a 5 s limit). words() has shlex's states in posix mode with
whitespace_split, and collects each word in a list.

Standard library only: copied to plugin/hooks (cmdwords, mergegate, tool_call) by mac/build.sh.
"""

from __future__ import annotations

SPACE = " \t\r\n"  # shlex's whitespace
QUOTES = "'\""


def words(line: str, punct: str = "", comments: bool = False) -> list[str]:
    """What shlex gives in posix mode with whitespace_split: shlex.split(line) by default, and with punct and comments
    list(shlex.shlex(line, posix=True, punctuation_chars=punct)). Raises ValueError where shlex does."""
    return _Reader(line, punct, comments).read()


class _Reader:
    """shlex's states, one method each: " " between words, "a" in a word, "c" in a run of punctuation, a quote in a
    quoted part, "\\" after a backslash. Each takes the next character ("" at the end) and says whether to read on."""

    def __init__(self, line: str, punct: str, comments: bool) -> None:
        self.line, self.punct, self.comments = line, punct, comments
        self.i = 0
        self.out: list[str] = []
        self.tok: list[str] = []
        self.state = " "
        self.quoted = False  # the word had a quoted part: kept even when empty
        self.esc_from = " "  # the state a backslash goes back to
        self.back = ""  # a character a run of punctuation gave back, read next

    def read(self) -> list[str]:
        step = {" ": self.space, "a": self.word, "c": self.word, "\\": self.escape}
        while True:
            if self.back:
                ch, self.back = self.back, ""
            elif self.i < len(self.line):
                ch, self.i = self.line[self.i], self.i + 1
            else:
                ch = ""
            if not step.get(self.state, self.quote)(ch):
                break
        self.emit()
        return self.out

    def emit(self) -> None:
        if self.tok or self.quoted:
            self.out.append("".join(self.tok))
        self.tok.clear()
        self.quoted = False

    def comment(self) -> None:
        j = self.line.find("\n", self.i)
        self.i = len(self.line) if j < 0 else j + 1

    def space(self, ch: str) -> bool:
        if not ch:
            return False
        if ch in SPACE:
            self.emit()
        elif self.comments and ch == "#":
            self.comment()
        elif ch == "\\":
            self.esc_from, self.state = "a", ch
        elif ch in self.punct:
            self.tok.append(ch)
            self.state = "c"
        elif ch in QUOTES:
            self.state = ch
        else:
            self.tok.append(ch)
            self.state = "a"
        return True

    def word(self, ch: str) -> bool:
        if not ch:
            return False
        if ch in SPACE or self.comments and ch == "#":
            if ch == "#":
                self.comment()
            self.state = " "
            self.emit()
        elif self.state == "c":
            if ch in self.punct:
                self.tok.append(ch)
            else:
                self.back = ch
                self.state = " "
                self.emit()
        elif ch in QUOTES:
            self.state = ch
        elif ch == "\\":
            self.esc_from, self.state = "a", ch
        elif ch in self.punct:
            self.back = ch
            self.state = " "
            self.emit()
        else:
            self.tok.append(ch)
        return True

    def quote(self, ch: str) -> bool:
        self.quoted = True
        if not ch:
            raise ValueError("No closing quotation")
        if ch == self.state:
            self.state = "a"
        elif ch == "\\" and self.state == '"':
            self.esc_from, self.state = self.state, ch
        else:
            self.tok.append(ch)
        return True

    def escape(self, ch: str) -> bool:
        if not ch:
            raise ValueError("No escaped character")
        if self.esc_from in QUOTES and ch != "\\" and ch != self.esc_from:
            self.tok.append("\\")  # in quotes, a backslash stays unless it escapes the quote or itself
        self.tok.append(ch)
        self.state = self.esc_from
        return True
