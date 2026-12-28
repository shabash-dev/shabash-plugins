"""Secrets out of every excerpt before it leaves the Mac.

Session logs and commits carry whatever was pasted into them: an API key in a curl command, a token in a .env that was
printed, a private key. Before any request to Claude (Shabash's relay, an API key, Bedrock, Vertex, a personal login),
ai.ask_ai() passes its data through scrub_data(), which replaces what looks like a secret with a placeholder such as
[redacted key]. ~/.shabash/sent.jsonl records how many of each kind were removed, and Settings → Privacy shows it.

It matches known key formats and obvious assignments, so it can miss a secret in a shape it doesn't know. It is a net,
not a guarantee: keeping secrets out of sessions is still the only sure way.
"""

from __future__ import annotations

import bisect, collections, re, threading
from typing import TYPE_CHECKING, overload

import runsub  # re.sub that tries one start per run: standard library only, copied beside this file

if TYPE_CHECKING:
    from typing import Callable, Mapping, Optional, Sequence, Tuple, TypeVar, Union

    T = TypeVar("T")
    V = TypeVar("V")  # a request's field: text, or what goes through as it is
    Rep = Callable[["re.Match[str]"], "Optional[_Keep]"]  # a replacement chosen from the match: KEEP, or None
    Replacement = Union[str, "_Keep", Rep]  # a placeholder for the whole match, KEEP, or a function of the match
    Step = Tuple[str, runsub.Matcher, Replacement]  # one of PATTERNS

KEY = "[redacted key]"


class _Keep:
    """KEEP's kind: there is one, so a replacement is KEEP exactly when it's one of these."""


KEEP = _Keep()  # replacement marker: keep group 1 (the name), replace the rest of the match

# A prefixed key can sit right after a word character that isn't a letter or digit ("my_sk-ant-…"), or after a
# URL-encoded "=" or ":" ("key%3Dsk-ant-…"), where \b doesn't hold.
P = r"(?:(?<![A-Za-z0-9])|(?<=%[0-9A-Fa-f]{2}))"

# What a secret-sounding name's value is when it isn't a secret: a placeholder, a reference, a word from docs.
_PLACEHOLDER_WORDS = {
    "undefined",
    "null",
    "nil",
    "none",
    "required",
    "optional",
    "true",
    "false",
    "empty",
    "string",
    "changeme",
    "redacted",
    "example",
    "secret",
    "password",
    "token",
    "hidden",
    "unset",
    "missing",
    "todo",
    "tbd",
    "n/a",
    "na",
    "default",
    "dummy",
    "test",
    "sample",
    "placeholder",
}
_REFERENCE = re.compile(
    r"^(?:<.*>?|\$\{.*|\{\{.*|\$[A-Za-z_(].*|%[A-Za-z_].*%?|\[redacted.*|x{3,}|\*{3,}|\.{3,}|…"
    r"|(?:process\.env|os\.environ|os\.getenv|getenv|env\.|ENV\[|secrets\.|vars\.|config\.|settings\.).*)$",
    re.I,
)


def _real_value(v: str, min_len: int) -> bool:
    """Whether a value could be a real secret: not a placeholder, a reference or too short.

    Placeholders are such as "undefined", "<your key>", "${TOKEN}" and "xxxx".
    """
    bare = v.strip("\"'`")
    if len(bare) < min_len:
        return False
    if bare.lower().rstrip(".,;") in _PLACEHOLDER_WORDS:
        return False
    if _REFERENCE.match(bare):
        return False
    if re.fullmatch(r"(.)\1+", bare):
        return False  # "aaaaaaaaaaaa", "000000000000"
    return True


_ENDS_SECRET = re.compile(
    r"(?:password|passwd|pwd|secret|token|api[_\-]?key|apikey|access[_\-]?key|private[_\-]?key|credentials?)\\*[\"']?\s*[=:]\s*\\*[\"']?$",
    re.I,
)


def _named(min_len: int, short: int) -> Rep:
    """Make the replacement for a named value; a short one counts when its name says it's the secret.

    It's for the assignment pattern: a name that ends in the secret word and is written as code
    (JWT_SECRET=, "token":, api-key=) holds the secret itself, so a short value counts; one that goes on
    (TOKEN_LIMIT, PASSWORD_MIN_LENGTH) only describes it.

    Prose ("the token: expired") has no =, quote or _ and keeps the long minimum.
    """

    def rep(m: re.Match[str]) -> _Keep | None:
        name, v = m.group(1), m.group("value")
        code = "=" in name or '"' in name or "'" in name or re.search(r"[_\-]", name)
        n = (
            short if _ENDS_SECRET.search(name) and code and not re.match(r"[\"']?[/~]|.*\(", v) else min_len
        )  # not a path or a call
        return KEEP if _real_value(v, n) else None

    return rep


def _value(min_len: int) -> Rep:
    """Make a replacement that hides a pattern's value only when it's a real one.

    It keeps group 1 and replaces the rest: the value, and what follows it up to the quote that closes it.
    """

    def rep(m: re.Match[str]) -> _Keep | None:
        return KEEP if _real_value(m.group("value"), min_len) else None

    return rep


# assignment's pieces, each written once: the secret words a name may end in, a Key/Token suffix, a name's `_part`s,
# the = or : and quotes after it, and the check that the value isn't a number or a placeholder (all re.I)
_WORDS = (
    r"(?:password|passwd|pwd|secret|token|api[_\-]?key|apikey|access[_\-]?key|private[_\-]?key|client[_\-]?secret"
    r"|auth[_\-]?token|credentials?)"
)
_SUFFIX = r"(?:key|token|value|string|str|b64|base64|hex)?"
_PARTS = r"(?:[_\-][A-Za-z0-9]+)*"
# A quote may be escaped (\"token\": \"…\", JSON kept inside JSON, as transcripts hold it), and its backslash is the
# quote's, never the value's. A value that opened with a quote goes on to the quote that closes it on its line, the
# same one behind as many backslashes, so one with a space, a comma, a semicolon or an escaped quote in it goes whole.
_OPEN = r"""(?:(?P<slashes>\\{0,8})(?P<quote>["']))?"""
_CLOSE = r"""(?(quote)(?:[^\n]*?(?<!\\)(?=(?P=slashes)(?P=quote)))?)"""
_SET = r"""(?:\\{0,8}["'])?\s*[=:]\s*""" + _OPEN
_CHAR = r"""(?:[^\s"'`,;&\\]|\\(?!\\{0,8}["']))"""  # one character of a value with no quotes
_REAL_VALUE = r"""(?!\[redacted)(?![0-9.]+(?!""" + _CHAR + "))"
_VALUE = r"(?P<value>" + _CHAR + "+)" + _CLOSE
# What the other patterns leave of a login after its header's name (Authorization: Basic joe:p!w, "Authorization": "token …").
# It can take a second secret's name along with the login, so it runs after every step that finds a secret by its name: read
# before one, it hides the name and leaves that secret's value. It's last in PATTERNS and last in toolkit.redact_text, and
# text that goes through both gets BEFORE_LOGIN first, never the whole of PATTERNS.
_KIND = "(?:basic|bearer|token|digest|negotiate|ntlm|hawk|api-?key|aws4-hmac-sha256)"
LOGIN_KIND = re.compile(r"""[\\"'`\[]*(?:""" + _KIND + r"\\*)?", re.I)  # a kind and its quotes, with no login in it
_MARK = r"(?:\[(?:redacted[^\]\n]{0,20}|secret|key|…)\]|…)"  # what stands where a secret was
_GAP = r"(?:\\?[ \t])"  # a space, which the shell may have escaped; 99 at most in a row, so no run is read twice
# To the space or quote that ends it, or the ; & or | a shell command ends at, so the next command stays (AWS4's
# SignedHeaders=host;date goes whole). What may hold a space goes whole: a mark, $(…), {…}, <…> and a Digest's quoted
# part (realm="a b"), and a comma goes on to the next part. A second header joined on is read on its own
_RUN = (
    "(?:"
    + _MARK
    + r"""|\$\([^()\n]*\)?|\{[^{}\n"']*\}|<[^<>\n"']*>|=\\{0,8}"(?=[\w…+/"])[^"\n]*"?|,\s+(?=[\w\-]+=)"""
    + r"""|signedheaders=[^\s"'\\,]*|(?!authorization\W)[^\s"'\\;&|]|\\(?!\\{0,8}["']))+"""
)
# Group 1 is what stays: the name (not in authorization = getHeader1(req), which is code), and the login's kind. With a
# kind not in the list, or none, the login needs 8 characters and a digit ("Authorization: required" is prose; … is a kind
# toolkit.redact_text cut). With no header, only what's joined to a mark is known to be a login's (Bearer [redacted
# key]~rest). A login that opened with a quote goes on to the quote that closes it, or to its line's end. A word that has
# a login's shape goes too: "Authorization: Bearer header", "authorization = require_user_v2".
LOGIN = re.compile(
    r"""((?!authorization\s*=\s*[\w.:<>\-]+[(\[])authorization(?:\\{0,8}["']\]?\s*[=:,]|\s*[=:])"""
    + _GAP
    + r"""{0,99}(?:\[\s{0,99}(?=\\{0,8}["'`]))?"""
    + _OPEN
    + "`?(?:"
    + _KIND
    + _GAP
    + r"""{1,99}(?:\\{0,8}["'](?=[\w\[…]))?|(?:(?:[a-z][\w\-]*|…)[ \t]{1,99})?(?="""
    + _MARK
    + r"""|(?=[^\s"'\\]{8})[^\s"'\\0-9]{0,200}[0-9]))|\b(?:basic|bearer)[ \t]{1,99}(?="""
    + _MARK
    + "))(?P<login>"
    + _RUN
    + r"""(?(quote)(?:[^\n]*?(?<!\\)(?=(?P=slashes)(?P=quote))|[^\n]*)))""",
    re.I,
)
# Only names a login, or stands where one was: $CREDS, {token}, <base64>, $(cat file), "$USER:$PASS", %s\n, a mark, "...".
# No two alternatives can take the same character, or a row of marks before a login would be read every way (24 took 3 s).
# A : in brackets with no $ or % after it may be a login written out: $(echo -n joe:pw | base64)
_NAMES_ONE = re.compile(
    "(?:" + _MARK + r"""|[$%]\w*|[{(<]+(?:[^(){}<>:\n]|:(?=["']?[$%]))*[)}>]|\\[nr](?!\w)|[^\w\s"'{<(\[$%…])+""",
    re.I,
)


def is_login(m: re.Match[str]) -> bool:
    """Whether what LOGIN found after a header holds a login, and doesn't only name one."""
    return not _NAMES_ONE.fullmatch(m.group("login"))


# what must follow a secret's name for `assignment`: = or :, then a value that isn't a number or a placeholder. Only
# ever matched at one place (runsub's gate, at a name's end), where it reads once: the slow-pattern check sees a search
NAME_THEN = re.compile(_SET + _REAL_VALUE + _CHAR, re.I)
SECRET_WORD = re.compile(_WORDS + _SUFFIX, re.I)
SECRET_WORD_MAX = 19  # its longest: client_secret + base64
# a name up to this long is read by the assignment pattern itself, which costs it the square of its length: 64,000
# steps at most, quicker than reading the name once in Python (a text of real secrets went 6 ms → 17 ms without it)
SHORT_NAME = 256
_NAME_RUN = re.compile(r"[A-Za-z0-9_\-]*", re.I)
_BEFORE_WORD = re.compile(r"[A-Za-z0-9_]*", re.I)  # what may come before the secret word in a name
_PART_BREAK = re.compile(r"[_\-](?![A-Za-z0-9])", re.I)  # a _ or - with no part after it
_PART_START = re.compile(r"[_\-]")
# a name's start that reaches a secret word before its first -, as the pattern's own start does: the first check, made
# at every start runsub tries, in one call
_WORD_BEFORE_DASH = re.compile(r"[A-Za-z0-9_]*?" + _WORDS, re.I)


# assignment with a greedy start, met only once the name is known to hold a secret word that reaches its end
def _assignment(start: str) -> re.Pattern[str]:
    """Build the pattern that finds a value given to a secret's name.

    It's NAME=value, its name's start taken lazily ("*?", the pattern as written) or greedily ("*").
    """
    return re.compile(
        r"((?<![A-Za-z0-9])[A-Za-z0-9_]" + start + _WORDS + _SUFFIX + _PARTS + _SET + ")" + _REAL_VALUE + _VALUE, re.I
    )


_ASSIGNMENT_FROM_RIGHT = _assignment("*")


class _Named:
    """The pattern for a value given to a secret's name, read in one pass so long names stay fast.

    Match gives what the pattern's own match gives at that place. Its lazy start tried each secret word in a name from
    the left, and each word's `_part_part…` ran to the name's end again: seconds on long runs of secret words with a
    `__` in them, before every AI request. So each name is read once, by runsub's first start in it: its end, whether
    the value after it counts, where a secret word may end (the end, or each _ or - from which `_part`s run to it) and
    where secret words start. A start is then checked against those, and only when a word in reach ends at one of
    those places does the pattern run, from its rightmost word, which gives the same match: group 1 starts where the
    match does and ends after the same `=`.
    """

    def __init__(self, lazy: re.Pattern[str]) -> None:
        self.lazy = lazy
        # each thread's name last read, as one record: (its text, the start it was read from, its end, and for a long
        # one (whether the value after it counts, where a secret word may end in it, where secret words start in it),
        # else None). runsub tries each part of a-b-c…=v in turn, each in the same name: it's read once, never
        # to its end again for each part (secret--secret--…x=v). Per thread: the server, a writeup and a report scrub at
        # once, and a shared record let one thread check its text against another's name (2nd review: secrets out)
        self._here = threading.local()

    def match(self, text: str, pos: int = 0) -> re.Match[str] | None:
        if self._read(text, pos)[2] - pos <= SHORT_NAME:
            return self.lazy.match(text, pos)  # a short name costs the pattern little: it's read as it always was
        if not _WORD_BEFORE_DASH.match(text, pos):
            return None  # no secret word before the name's first -: the pattern can't match here
        return _ASSIGNMENT_FROM_RIGHT.match(text, pos) if self._named(text, pos) else None

    def search(self, text: str, pos: int = 0) -> re.Match[str] | None:
        return self.lazy.search(text, pos)

    def sub(self, rep: Callable[[re.Match[str]], str], text: str) -> str:
        return self.lazy.sub(rep, text)

    def _read(self, text: str, s: int) -> tuple[str, int, int, tuple[bool, list[int], list[int]] | None]:
        """This thread's record of the name s is in: read again when s is in another name or another text."""
        last = getattr(self._here, "last", None)
        if last is None or last[0] is not text or not last[1] <= s < last[2]:
            run = _NAME_RUN.match(text, s)
            last = self._here.last = (text, s, run.end() if run else s, None)
        return last

    def _name(self, text: str, s: int) -> tuple[bool, list[int], list[int]]:
        """Read where secret words start and may end in a long name, and whether the value after it counts.

        It's the name s is in: (whether the value after it counts, where a secret word may end in it, where
        secret words start in it), from where it was first read, ascending.
        """
        text, s, e, long = self._read(text, s)  # s: where the name was first met, so it's read whole from there
        if long is None:
            broken = s - 1  # the last _ or - in the name with no part after it: no `_part`s run to the end past it
            for b in _PART_BREAK.finditer(text, s, e):
                broken = b.start()
            ends = [m.start() for m in _PART_START.finditer(text, broken + 1, e)] + [e]
            words, w = [], SECRET_WORD.search(text, s, e)
            while w:
                words.append(w.start())
                w = SECRET_WORD.search(text, w.start() + 1, e)
            long = (bool(NAME_THEN.match(text, e)), ends, words)
            self._here.last = (text, s, e, long)
        return long

    def _named(self, text: str, s: int) -> bool:
        counts, ends, words = self._name(text, s)
        if not counts:
            return False
        before = _BEFORE_WORD.match(text, s)  # the name before its secret word has no -
        last = before.end() if before else s
        for w in words[bisect.bisect_left(words, s) : bisect.bisect_right(words, last)]:
            for p in ends[bisect.bisect_right(ends, w) : bisect.bisect_right(ends, w + SECRET_WORD_MAX)]:
                if SECRET_WORD.fullmatch(text, w, p):
                    return True
        return False


# (kind, pattern, replacement). Replacement is a placeholder for the whole match, KEEP (keep group 1, replace the
# rest), or a function of the match returning KEEP, or None to leave the match alone. A pattern that opens with a
# lookbehind or \b is searched only where its start is (runsub.Starts' second pattern, such as a key's prefix): re
# alone runs it at every character, 80 ms for each of these on 2 MB of transcript.
PATTERNS: list[Step] = [
    (
        "private_key",
        re.compile(
            r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY(?: BLOCK)?-----|\Z)"
        ),
        "[redacted private key]",
    ),
    ("anthropic", runsub.Starts(re.compile(P + r"sk-ant-[A-Za-z0-9_\-]{16,}"), re.compile(r"sk-ant-")), KEY),
    # a real OpenAI key is random: it has a digit and a capital letter (sk-learn-pipeline-v2 is a library, not a key)
    (
        "openai",
        re.compile(
            P + r"sk-(?:proj-|svcacct-|admin-)?(?=[A-Za-z0-9_\-]*[0-9])(?=[A-Za-z0-9_\-]*[A-Z])[A-Za-z0-9_\-]{20,}"
        ),
        KEY,
    ),
    (
        "stripe",
        runsub.Starts(
            re.compile(P + r"(?:(?:sk|rk)_(?:live|test)_[0-9A-Za-z]{10,}|whsec_[0-9A-Za-z]{20,})"),
            re.compile(r"(?:sk|rk)_(?:live|test)_|whsec_"),
        ),
        KEY,
    ),
    ("twilio", runsub.Starts(re.compile(P + r"SK[0-9a-fA-F]{32}\b"), re.compile(r"SK")), KEY),
    ("mailgun", runsub.Starts(re.compile(P + r"key-[0-9a-f]{32}\b"), re.compile(r"key-")), KEY),
    (
        "aws_key_id",
        runsub.Starts(
            re.compile(P + r"(?:AKIA|ASIA|AGPA|AIDA|AROA|ANPA)[0-9A-Z]{16}\b"),
            re.compile(r"AKIA|ASIA|AGPA|AIDA|AROA|ANPA"),
        ),
        KEY,
    ),
    (
        "github",
        runsub.Starts(
            re.compile(P + r"(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{22,})"),
            re.compile(r"gh[pousr]_|github_pat_"),
        ),
        KEY,
    ),
    (
        "gitlab",
        runsub.Starts(
            re.compile(P + r"gl(?:pat|ptt|dt|rt|cbt|oas|soat|ft)-[A-Za-z0-9_\-]{20,}"),
            re.compile(r"gl(?:pat|ptt|dt|rt|cbt|oas|soat|ft)-"),
        ),
        KEY,
    ),
    ("huggingface", runsub.Starts(re.compile(P + r"hf_[A-Za-z0-9]{30,}"), re.compile(r"hf_")), KEY),
    (
        "sendgrid",
        runsub.Starts(re.compile(P + r"SG\.[A-Za-z0-9_\-]{16,}\.[A-Za-z0-9_\-]{16,}"), re.compile(r"SG\.")),
        KEY,
    ),
    (
        "slack_webhook",
        re.compile(r"(https?://hooks\.slack\.com/(?:services|workflows|triggers)/)[A-Za-z0-9/_\-]{8,}", re.I),
        KEEP,
    ),
    (
        "slack",
        runsub.Starts(
            re.compile(P + r"(?:xox[abposre]-[A-Za-z0-9\-]{10,}|xapp-\d-[A-Za-z0-9\-]{10,})"),
            re.compile(r"xox[abposre]-|xapp-"),
        ),
        KEY,
    ),
    ("google", runsub.Starts(re.compile(P + r"AIza[0-9A-Za-z_\-]{35}\b"), re.compile(r"AIza")), KEY),
    (
        "supabase",
        runsub.Starts(
            re.compile(P + r"(?:sb_secret_[A-Za-z0-9_\-]{10,}|sbp_[A-Za-z0-9]{20,})"), re.compile(r"sb_secret_|sbp_")
        ),
        KEY,
    ),
    (
        "linear",
        runsub.Starts(re.compile(P + r"lin_(?:api|oauth)_[A-Za-z0-9]{20,}"), re.compile(r"lin_(?:api|oauth)_")),
        KEY,
    ),
    ("npm", runsub.Starts(re.compile(P + r"npm_[A-Za-z0-9]{36}\b"), re.compile(r"npm_")), KEY),
    # services whose key says whose it is by how it starts: OpenRouter, xAI, Groq, Atlassian (Jira), DigitalOcean,
    # Shopify, PyPI, Sentry, Google sign-in, Replicate, Figma, Notion, Databricks, Resend, Vercel (its vercel.com/changelog
    # gives each token's start and no length) and Cloudflare (40 characters and a checksum; one with no digit in it is
    # taken for a long name in code). The last three go on over every character a token may hold (RFC 6750's list): the
    # patterns after this one skip a value that starts with a placeholder, so a longer key would keep its end
    (
        "service",
        runsub.Starts(
            re.compile(
                P + r"(?:sk-or-v1-[0-9a-f]{40,}|xai-[A-Za-z0-9]{40,}|gsk_[A-Za-z0-9]{40,}|AT[AC]TT3[A-Za-z0-9_\-=]{40,}"
                r"|do[opr]_v1_[0-9a-f]{40,}|shp(?:at|ca|pa|ss)_[0-9A-Fa-f]{32,}|pypi-AgE[A-Za-z0-9_\-]{40,}"
                r"|sntry[su]_[A-Za-z0-9_\-+/=]{40,}|ya29\.[A-Za-z0-9_\-]{20,}|GOCSPX-[A-Za-z0-9_\-]{20,}"
                r"|r8_[A-Za-z0-9]{30,}|figd_[A-Za-z0-9_\-]{30,}|ntn_[A-Za-z0-9]{40,}|dapi[0-9a-f]{32}\b"
                r"|(?:re_[1-9A-HJ-NP-Za-km-z]{8}_[1-9A-HJ-NP-Za-km-z]{24}\b|vc[piark]_[A-Za-z0-9]{20}"
                r"|cf(?:k|ut|at|ast|oat)_(?=[A-Za-z0-9_\-]{0,47}[0-9])[A-Za-z0-9_\-]{40})[A-Za-z0-9_\-.~+/=]*)"
            ),
            re.compile(
                r"sk-or-v1-|xai-|gsk_|AT[AC]TT3|do[opr]_v1_|shp|pypi-AgE|sntry|ya29\.|GOCSPX-|r8_|figd_|ntn_|dapi"
                r"|re_|vc[piark]_|cf(?:k|ut|at|ast|oat)_"
            ),
        ),
        KEY,
    ),
    (
        "jwt",
        runsub.Starts(
            re.compile(P + r"eyJ[A-Za-z0-9_\-]{8,}\.eyJ[A-Za-z0-9_\-]{8,}\.[A-Za-z0-9_\-]{8,}"), re.compile(r"eyJ")
        ),
        KEY,
    ),
    # user:password@ in a URL (redis://:password@ has no user): the password goes, the rest stays readable. One with a /
    # in it counts too, but not a port and path with an @ further on (http://localhost:3000/@me)
    (
        "url_password",
        runsub.Starts(
            re.compile(
                r"(?<=[a-z0-9+.\-])(://[^\s:/@]*:)(?:[^\s@/]{3,}|(?![0-9]+/|[$<{\[])[^\s@]{3,200})(?=@)",
                re.I,
            ),
            re.compile("://"),
        ),
        KEEP,
    ),
    # a Sentry DSN's key: https://<key>@o1.ingest.sentry.io/1 keeps the host and project
    (
        "sentry_dsn",
        runsub.Starts(
            re.compile(r"(\bhttps?://)[A-Za-z0-9]{6,}(?::[A-Za-z0-9]+)?(?=@[A-Za-z0-9.\-]*\bsentry\.io\b)", re.I),
            re.compile("https?://", re.I),
        ),
        KEEP,
    ),
    ("bearer", runsub.Starts(re.compile(r"(\b[Bb]earer\s+)[A-Za-z0-9_\-.=+/]{16,}"), re.compile("[Bb]earer")), KEEP),
    # Authorization: Basic <base64 of user:password>
    (
        "basic_auth",
        re.compile(r"((?:proxy-)?authorization" + _SET + r"basic\s+)[A-Za-z0-9+/]{6,}={0,2}", re.I),
        KEEP,
    ),
    # curl -u user:password (and --user): the user stays
    (
        "curl_user",
        re.compile(
            r"""(\bcurl\b[^\n|;&]*?\s(?:-u\s*|--user[=\s]+)"""
            + _OPEN
            + r"""[^\s:"']+:)(?P<value>(?:[^\s"'\\]|\\(?!\\{0,8}["']))+)"""
            + _CLOSE
        ),
        _value(3),
    ),
    # mysql -pS3cret, -p'S3cret': the password glued to -p (a lone -p asks for it, -P is the port)
    (
        "mysql_password",
        re.compile(
            r"""(\bmysql(?:dump|admin|import|show|check)?\b[^\n|;&]*?\s-p)(?!\[redacted)(?P<value>\\{0,8}'[^'\n]+'|\\{0,8}"[^"\n]+"|[^\s"']+)"""
        ),
        _value(3),
    ),
    # PGPASSWORD=…, MYSQL_PWD=…: an environment variable that only ever holds a password; short ones count too
    (
        "env_password",
        re.compile(
            r"""(?<![A-Za-z0-9])([A-Z][A-Z0-9_]*(?:PASSWORD|PASSWD|PWD)=""" + _OPEN + r""")(?!\[redacted)""" + _VALUE
        ),
        _value(4),
    ),
    # NAME=value, NAME: value, "name": "value", for secret-sounding names with a long value, or 6 characters and up when
    # the name ends in the secret word (JWT_SECRET=s3cr3tvalue); never a plain number or a placeholder. The name may run
    # into the word (DBPASSWORD, my_api_key) and end in _SOMETHING or a Key/Token suffix, but not in another word
    # (secretName, tokenizer, passwords).
    (
        "assignment",
        _Named(_assignment("*?")),
        _named(12, 6),
    ),
    # --password value, --token=value on a command line
    (
        "flag",
        re.compile(
            r"""(--(?:password|passwd|token|secret|api-key|apikey|access-key|client-secret)(?:=|\s+)"""
            + _OPEN
            + r""")(?!\[redacted)(?P<value>(?:[^\s"'`\\]|\\(?!\\{0,8}["']))+)"""
            + _CLOSE,
            re.I,
        ),
        _value(8),
    ),
    # an AWS secret key after its name with no = between them ("aws configure set aws_secret_access_key …", "Secret
    # access key | …"). Only beside its name: 40 characters with a / among them can be a path
    (
        "aws_secret",
        re.compile(
            r"""(secret[_\- ]?(?:access[_\- ]?)?key(?:\\{0,8}["'`])?(?:\s{1,4}is)?[\s=:|]{1,8}(?:\\{0,8}["'`])?)"""
            r"""[A-Za-z0-9+/]{40}(?![A-Za-z0-9+/=_\-]|\.[A-Za-z0-9])""",
            re.I,
        ),
        KEEP,
    ),
    # what's left of a login after its header's name (LOGIN): last, so it only adds to what the patterns above remove
    (
        "basic_auth",
        runsub.Starts(LOGIN, re.compile("[AaBb](?:[Uu][Tt][Hh][Oo]|[Ee][Aa][Rr]|[Aa][Ss][Ii])")),
        lambda m: KEEP if is_login(m) else None,
    ),
]

# All but LOGIN, for text that toolkit.redact_text reads next: it reads with LOGIN itself, last.
BEFORE_LOGIN = PATTERNS[:-1]
# LOGIN alone, for a command commitchecks.clean_step has split.
LOGIN_ONLY = PATTERNS[-1:]

# Each run and start is compiled with its pattern's flags, so it takes exactly the characters the pattern takes.
# For a pattern that could start a match at many places inside one long run (after every "_" in "A_A_A…", at every
# "sk-" in "sk-sk-sk-…"), the run its matches start in and where in a run one can start: runsub tries only the first,
# which finds the same matches, so a long token costs its length, not its length squared (8,000 underscores took
# assignment 2 s before every AI request). assignment's gate: every name in a run of name-like characters ends where the
# run does, so a run not followed by what assignment needs after a name (= or :, then a value that isn't a number or a
# placeholder) holds no match and isn't tried at all.
RUNS: dict[str, tuple["re.Pattern[str]", "re.Pattern[str]", runsub.Gate]] = {
    "openai": (re.compile(r"[A-Za-z0-9_\-]+"), re.compile(P + r"sk-"), None),
    "curl_user": (re.compile(r"[^\n|;&]+"), re.compile(r"\bcurl\b"), None),
    "mysql_password": (re.compile(r"[^\n|;&]+"), re.compile(r"\bmysql(?:dump|admin|import|show|check)?\b"), None),
    "env_password": (re.compile(r"[A-Z0-9_]+"), re.compile(r"(?<![A-Za-z0-9])[A-Z]"), None),
    "assignment": (  # re.I, as assignment is: it lets ſ, K (Kelvin), ı and İ match [A-Za-z] and the secret words
        re.compile(r"[A-Za-z0-9_]+", re.I),
        re.compile(r"(?<![A-Za-z0-9])[A-Za-z0-9_]", re.I),
        (re.compile(r"[A-Za-z0-9_\-]+", re.I), NAME_THEN),
    ),
}

_SHORTER = ("[redacted]", "[secret]", "[key]", "[…]")
# How every placeholder starts. A value that starts with one was already replaced by a pattern before (PGPASSWORD=hunter22
# is env_password's PGPASSWORD=[secret], which `assignment` reads as an 8-character password): it is replaced again
# as it always was, so the text sent doesn't change, but it isn't counted a second time.
_PLACED = ("[redacted",) + _SHORTER[1:]


def _fit(placeholder: str, room: int) -> str:
    """The placeholder, or a shorter one, so that scrubbing never makes the text longer than it was."""
    if len(placeholder) <= room:
        return placeholder
    for p in _SHORTER:
        if len(p) <= room:
            return p
    return "*" * room


@overload
def scrub_secrets(text: str, steps: Sequence[Step] = ...) -> tuple[str, collections.Counter[str]]: ...
@overload
def scrub_secrets(text: T, steps: Sequence[Step] = ...) -> tuple[T, collections.Counter[str]]: ...
def scrub_secrets(text: object, steps: Sequence[Step] = PATTERNS) -> tuple[object, collections.Counter[str]]:
    """Replace the secrets in a text, and count each kind removed.

    It gives (the text, Counter of kinds removed).

    The result is never longer than the text. steps is BEFORE_LOGIN for a text toolkit.redact_text reads next.
    """
    found: collections.Counter[str] = collections.Counter()
    if not isinstance(text, str) or not text:
        return text, found
    for kind, rx, rep in steps:
        run, start, gate = RUNS.get(kind, (None, None, None))
        if runsub.find_first_match(rx, text, 0, run, start, gate) is None:
            continue  # most texts hold no secret: one look a kind, and nothing to put back together

        def sub(m: re.Match[str], kind: str = kind, rep: Replacement = rep) -> str | None:
            r = rep(m) if callable(rep) else rep
            if r is None:
                return None
            whole = m.group(0)
            keep = m.group(1) if isinstance(r, _Keep) else ""
            if not whole[len(keep) :].startswith(_PLACED):
                found[kind] += 1
            if isinstance(r, _Keep):
                return keep + _fit(KEY, len(whole) - len(keep))
            return _fit(r, len(whole))

        text = runsub.replace_parts([(rx, run, start, gate, sub)], text)
    return text, found


def secret_spans(lines: Sequence[str]) -> list[tuple[int, int]]:
    """List which of a file's lines each secret is on.

    Each is the first and last of the lines it's on, counted from 0.

    For a screen that leaves those lines out (rulesmap.find_keyish_lines). Not by LOGIN, which takes ordinary sentences
    too (`The Authorization: Bearer header must be present`): the screen would call an instruction a key.
    """
    text = "\n".join(lines)
    starts = [0]
    for line in lines:
        starts.append(starts[-1] + len(line) + 1)
    out: set[tuple[int, int]] = set()
    for kind, rx, rep in BEFORE_LOGIN:
        run, start, gate = RUNS.get(kind, (None, None, None))
        m = runsub.find_first_match(rx, text, 0, run, start, gate)
        while m is not None:
            r = rep(m) if callable(rep) else rep
            if r is not None:
                begins = m.end(1) if isinstance(r, _Keep) else m.start()
                out.add((bisect.bisect_right(starts, begins) - 1, bisect.bisect_right(starts, m.end()) - 1))
            m = runsub.find_first_match(rx, text, runsub.find_next_place(m, r is not None), run, start, gate)
    return sorted(out)


@overload
def scrub_card(card: str) -> str: ...
@overload
def scrub_card(card: T) -> T: ...
def scrub_card(card: object) -> object:
    """Return a JSON value with the secrets in each of its texts replaced, an object's names too.

    Each text is scrubbed on its own. A secret can end at a quote or run to a text's end, so scrubbed as one line of
    JSON, a pull request's title that quotes a token took its closing quote with it, and the card no longer read.
    """
    if isinstance(card, str):
        return scrub_secrets(card)[0]
    if isinstance(card, list):
        return [scrub_card(x) for x in card]
    if isinstance(card, dict):
        return {scrub_card(k): scrub_card(v) for k, v in card.items()}
    return card


def scrub_data(data: Mapping[str, V] | None) -> tuple[dict[str, V], dict[str, int]]:
    """Replace the secrets in a request's data, and count each kind removed.

    data is a dict of text fields, and the count is {kind: count}.

    A field never grows (a placeholder is shortened to fit, never the field around it), so it stays within the relay's
    limits.
    """
    found: collections.Counter[str]
    out: dict[str, V]
    found, out = collections.Counter(), {}
    for k, v in (data or {}).items():
        out[k], f = scrub_secrets(v)
        found += f
    return out, dict(found)
