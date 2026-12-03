"""SVG 2 path-data reader. Returns absolute segments without rendering or error recovery."""
from dataclasses import dataclass
import math
import re

# SVG numbers and whitespace are ASCII. Flags are separate one-character tokens.
NUMBER = re.compile(r"[+-]?(?:[0-9]*\.[0-9]+|[0-9]+)(?:[eE][+-]?[0-9]+)?")
WSP = " \t\r\n\f"
ARITY = {"M": 2, "L": 2, "H": 1, "V": 1, "C": 6, "S": 4, "Q": 4, "T": 2, "A": 7, "Z": 0}
COMMANDS = frozenset(ARITY) | {key.lower() for key in ARITY}
Point = tuple[float, float]


class PathDataError(ValueError):
    def __init__(self, offset, message):
        self.offset = offset
        super().__init__(f"character {offset}: {message}")


@dataclass(frozen=True, slots=True)
class Segment:
    """Absolute M/L/C/Q/A/Z command and operands in SVG order; Z ends at the subpath start."""
    command: str
    args: tuple[float, ...]
    start: Point
    end: Point


class _Reader:
    def __init__(self, data):
        self.data = data
        self.pos = 0

    def whitespace(self):
        while self.pos < len(self.data) and self.data[self.pos] in WSP:
            self.pos += 1

    def separator(self):
        start = self.pos
        self.whitespace()
        if self.data.startswith(",", self.pos):
            self.pos += 1
            self.whitespace()
        return self.pos != start

    def operands(self, cmd):
        result = []
        for index in range(ARITY[cmd]):
            if index:
                separated = self.separator()
                if cmd == "A" and index == 3 and not separated:
                    raise PathDataError(self.pos, "expected separator after arc rotation")
            if cmd == "A" and index in (3, 4):
                flag = self.data[self.pos:self.pos + 1]
                if flag not in ("0", "1"):
                    raise PathDataError(self.pos, "expected arc flag 0 or 1")
                self.pos += 1
                result.append(int(flag))
                continue

            token = NUMBER.match(self.data, self.pos)
            if token is None:
                raise PathDataError(self.pos, f"{cmd} expects number {index + 1} of {ARITY[cmd]}")
            literal = token.group()
            value = float(literal)
            if not math.isfinite(value):
                raise PathDataError(self.pos, "number is not finite")
            if cmd == "A" and index < 2 and literal.startswith("-"):
                # A negative radius must not disappear by underflow during conversion.
                mantissa = literal.lower().partition("e")[0]
                if any(d in "123456789" for d in mantissa):
                    raise PathDataError(self.pos, "negative arc radius")
            self.pos = token.end()
            result.append(value)
        return result


def _segment(letter, values, start, subpath, previous, offset):
    cmd = letter.upper()

    def point(x, y):
        if letter.islower():
            return start[0] + x, start[1] + y
        return x, y

    def reflected(curve):
        if previous is not None and previous.command == curve:
            x, y = previous.args[-4:-2]
            return start[0] + (start[0] - x), start[1] + (start[1] - y)
        return start

    if cmd == "Z":
        return Segment("Z", (), start, subpath)
    if cmd == "H":
        args = (point(values[0], 0)[0], start[1])
        cmd = "L"
    elif cmd == "V":
        args = (start[0], point(0, values[0])[1])
        cmd = "L"
    elif cmd == "A":
        args = (*values[:5], *point(*values[5:]))
    else:
        args = tuple(coord for i in range(0, len(values), 2) for coord in point(*values[i:i + 2]))
        if cmd in ("S", "T"):
            cmd = "C" if cmd == "S" else "Q"
            args = (*reflected(cmd), *args)
    if not all(math.isfinite(v) for v in args):
        raise PathDataError(offset, f"{letter} produces a non-finite absolute coordinate")
    return Segment(cmd, args, start, args[-2:])


def parse_path(data: str) -> tuple[Segment, ...]:
    """Parse the entire d value. An empty SVG path has no segments; errors carry zero-based offsets."""
    if not isinstance(data, str):
        raise PathDataError(0, "path data must be a string")
    reader = _Reader(data)
    reader.whitespace()
    segments = []
    current = subpath = (0.0, 0.0)
    implicit = None
    while reader.pos < len(data):
        offset = reader.pos
        letter = data[offset]
        if letter in COMMANDS:
            if not segments and letter.upper() != "M":
                raise PathDataError(offset, "first command must be moveto")
            reader.pos += 1
            reader.whitespace()
        elif letter.isalpha():
            raise PathDataError(offset, f"unsupported path command {letter!r}")
        elif implicit is not None:
            letter = implicit
            if data[offset] == ",":
                reader.separator()
        else:
            raise PathDataError(offset, "expected moveto or a new command")

        cmd = letter.upper()
        args = reader.operands(cmd)
        segment = _segment(letter, args, current, subpath, segments[-1] if segments else None, offset)
        segments.append(segment)
        current = segment.end
        if cmd == "M":
            subpath = current
            implicit = "l" if letter == "m" else "L"
        elif cmd == "Z":
            implicit = None
        else:
            implicit = letter
        reader.whitespace()
    return tuple(segments)


def validate_path(data: str) -> bool:
    """Boolean grammar and finite-geometry check, including SVG's empty-path production."""
    try:
        parse_path(data)
    except PathDataError:
        return False
    return True


def path_validator(data: str) -> bool:
    """Scene hook: a valid, nonempty path must be present. Use parse_path for error details."""
    try:
        return bool(parse_path(data))
    except PathDataError:
        return False
