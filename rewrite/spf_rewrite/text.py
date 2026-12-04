"""Decode blobs and apply the text rules that follow the path rewrite."""

import re
import subprocess
from datetime import datetime, timezone

from .roles import (
    AuthorDate, AuthorName, BlobBytes, Charset, Classified, EncaName, FileText,
    IncludeOperand, MessageBytes, MessageText, NewPath, OrigPath,
    ShortHash, SourceLine, StampRcs,
)
from .rules import Lists, Stop, _rename_basename, is_archive, message_spelling, operand_lookup

ENCA_OK: dict[EncaName, Charset] = {
    "windows-1251": "cp1251",
    "cp1251": "cp1251",
    "koi8-r": "koi8-r",
    "koi8-u": "koi8-r",
    "ibm866": "cp866",
    "cp866": "cp866",
    "utf-8": "utf-8",
    "iso-10646-ucs-2": "utf-16",
    "us-ascii": "ascii",
    "ascii": "ascii",
    "7bit ascii": "ascii",
}

CHAR_PATHS: tuple[OrigPath, ...] = (
    "devel/~pinka/lib/lowercase.f",
    "lib/ext/uppercase.f",
    "devel/~ac/lib/string/uppercase.f",
)
SINGLE_BYTE: frozenset[Charset] = frozenset({"cp1251", "cp866", "cp1252", "iso-8859-1"})

CONV_LINE = re.compile(br'^CREATE (WIN|KOI) C"(.*)" ",\s*$')
CHAR_CODE = re.compile(br"\[CHAR\][ \t]+([\x80-\xff])(?=\s|$)")
INCLUDE_S = re.compile(r'(S" )([^"]*)(")')
INCLUDE_REQ = re.compile(r"(REQUIRE\s+\S+\s+)(\S+)")
INCLUDE_INC = re.compile(r"(?<![\w-])(INCLUDE\s+)(\S+)")
# A path written as its own word. The same word is the operand of INCLUDE,
# REQUIRE, and S", so those three patterns are not needed.
PATH_LEXEME = re.compile(
    r"(?<![\w./\\:])((?:\.{1,2}[\\/])?~?[\w.+-]+(?:[\\/][\w.+~-]*)+|(?:\.{1,2}[\\/])[\w.+-]+)"
)


def _iconv(data: BlobBytes, source: Charset) -> FileText:
    proc = subprocess.run(
        ["iconv", "-f", source, "-t", "UTF-8"],
        input=data, capture_output=True, check=False,
    )
    if proc.returncode != 0:
        raise Stop(f"iconv {source} failed")
    return proc.stdout.decode("utf-8")


def _codec(data: BlobBytes, name: Charset) -> FileText:
    try:
        if name == "sjis-win":
            return _iconv(data, "SJIS-WIN")
        if name == "utf-16le":
            raw = data
            if len(raw) % 2 == 1:
                raw += b"\x00"
            text = raw.decode("utf-16-le")
            if len(data) % 2 == 1 and text.endswith("\x00"):
                text = text[:-1]
            return text
        if name in ("ascii", "utf-8"):
            return data.decode("utf-8")
        return data.decode(name)
    except UnicodeError as exc:
        raise Stop(f"cannot decode as {name}") from exc


def enca_name(data: BlobBytes) -> EncaName:
    proc = subprocess.run(
        ["enca", "-L", "russian", "-m"],
        input=data, capture_output=True, check=False,
    )
    if proc.returncode != 0:
        return "unknown"
    return proc.stdout.decode("ascii", "replace").strip().lower()


def _is_binary_ext(path: OrigPath) -> bool:
    low = path.lower()
    return low.endswith((
        ".bin", ".ico", ".bmp", ".gif", ".jpg", ".jpeg", ".png", ".tif",
        ".tiff", ".ttf", ".otf", ".wav", ".mp3", ".pdf", ".chm", ".doc",
        ".obj", ".lib", ".res", ".fres", ".names", ".const", ".cur",
        ".fon", ".sys", ".drv", ".ocx", ".cab",
    ))


_BMP_DIB = frozenset({12, 40, 52, 56, 64, 108, 124})


def _is_bmp(data: BlobBytes) -> bool:
    """Windows bitmap. `BM` alone is not enough: the reserved field is zero and the DIB size is a known header."""
    if len(data) < 18 or not data.startswith(b"BM"):
        return False
    if data[6:10] != b"\x00\x00\x00\x00":
        return False
    offset = int.from_bytes(data[10:14], "little")
    if offset < 14 or offset > len(data):
        return False
    dib = int.from_bytes(data[14:18], "little")
    return dib in _BMP_DIB


def _is_binary_magic(data: BlobBytes) -> bool:
    if _is_bmp(data):
        return True
    return data.startswith((
        b"\x89PNG", b"GIF8", b"\xff\xd8\xff", b"%PDF", b"PK\x03\x04",
        b"Rar!", b"\xd0\xcf\x11\xe0", b"MZ", b"\x7fELF", b"\x1f\x8b",
        b"CONS\x00", b"NAME",
    ))


def _is_utf8(data: BlobBytes) -> bool:
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


def _only_curly_quotes(data: BlobBytes) -> bool:
    """True when every byte at or above 0x80 is 0x91 or 0x92."""
    return any(byte >= 128 for byte in data) and all(byte < 128 or byte in (0x91, 0x92) for byte in data)


XML_MIXED = "devel/~ac/lib/lin/xml/xml.f"
XML_CP866_SENTENCE = "ниже то же самое, без выделения памяти".encode("cp866")
WFUNC_MIXED = "devel/~day/wfl/lib/wfunc.f"
WFUNC_CP866_LINES = (
    "расширить знак 16 -> 32".encode("cp866"),
    "отрицательное число".encode("cp866"),
)


def detect_encoding(data: BlobBytes) -> Charset:
    """Charset of these bytes, or binary, or mixed. Path rules are not applied."""
    if _is_binary_magic(data):
        return "binary"
    if not data or all(byte < 128 for byte in data):
        return "ascii"
    name = enca_name(data)
    if name in ENCA_OK:
        charset = ENCA_OK[name]
        if charset == "utf-8":
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:
                raise Stop("enca reported utf-8 but the bytes are not utf-8")
        elif charset == "ascii":
            try:
                data.decode("utf-8")
            except UnicodeDecodeError:
                charset = "cp1251"
        return charset
    if _only_curly_quotes(data):
        return "cp1252"
    if XML_CP866_SENTENCE in data or any(sentence in data for sentence in WFUNC_CP866_LINES):
        return "mixed"
    raise Stop(f"unclassified encoding {name!r}")


def classify_bytes(lists: Lists, path: OrigPath, data: BlobBytes) -> Classified:
    """Return ('binary', None) or ('text', unicode) or raise Stop."""
    folded = path.casefold()
    override = lists.override.get(folded)
    if override:
        if override in SINGLE_BYTE and _is_utf8(data):
            override = "utf-8"
        return "text", _decode_text(path, data, override)
    if folded in lists.binary or _is_binary_ext(path) or is_archive(path):
        return "binary", None
    try:
        charset = detect_encoding(data)
    except Stop as exc:
        raise Stop(f"{exc}: {path}") from exc
    if charset == "binary":
        return "binary", None
    if charset == "mixed":
        mixed = _decode_xml_mixed(path, data)
        if mixed is None:
            mixed = _decode_wfunc_mixed(path, data)
        if mixed is None:
            raise Stop(f"unclassified encoding 'unknown': {path}")
        return "text", mixed
    return "text", _decode_text(path, data, charset)


def _decode_text(path: OrigPath, data: BlobBytes, charset: Charset) -> FileText:
    try:
        return _prepare_literals(path, data, charset)
    except Stop as exc:
        raise Stop(f"{path}: {exc}") from exc


def _table_block(name: str, raw: bytes, codec: Charset) -> FileText:
    chars = raw.decode(codec)
    lines = [f"CREATE {name} HERE 0 C,"]
    for start in range(0, len(raw), 16):
        chunk = raw[start:start + 16]
        shown = chars[start:start + 16]
        comment = "\\ " + "".join(ch + (" " * 7) for ch in shown)
        data = "  " + " ".join(f"0x{byte:02X} C," for byte in chunk)
        lines.append(comment.rstrip())
        lines.append(data)
    lines.append("HERE OVER 1+ - SWAP C!")
    return "\n".join(lines)


def _conv_tables(data: BlobBytes) -> FileText | None:
    pieces = []
    changed = False
    for line in data.splitlines():
        match = CONV_LINE.match(line)
        if not match:
            pieces.append(line.decode("cp1251"))
            continue
        changed = True
        name = match.group(1).decode("ascii")
        codec = "cp1251" if name == "WIN" else "koi8-r"
        raw = match.group(2)
        if raw.startswith(b" "):
            raw = raw[1:]
        pieces.append(_table_block(name, raw, codec))
    if not changed:
        return None
    return "\n".join(pieces) + ("\n" if data.endswith(b"\n") else "")


def _char_codes(path: OrigPath, data: BlobBytes, charset: Charset) -> BlobBytes:
    if path not in CHAR_PATHS or charset not in SINGLE_BYTE:
        return data
    out = []
    for line in data.splitlines(keepends=True):
        if line.lstrip().startswith(b"\\"):
            out.append(line)
            continue
        out.append(CHAR_CODE.sub(lambda m: f"0x{m.group(1)[0]:02X}".encode("ascii"), line))
    return b"".join(out)


def _mime_line(line: SourceLine) -> FileText | None:
    match = re.search(br'S" (.*)"', line)
    if not match or not any(b >= 128 for b in match.group(1)):
        return None
    payload = match.group(1)
    try:
        as_koi = payload.decode("koi8-r")
    except UnicodeDecodeError:
        return None
    if "koi8-r" not in as_koi or "кодиров" not in as_koi:
        return None
    prefix = line[:match.start(1)].decode("cp1251")
    suffix = line[match.end(1):].decode("cp1251")
    return prefix + as_koi + suffix


def _decode_xml_mixed(path: OrigPath, data: BlobBytes) -> FileText | None:
    """CP866 comment inside the Windows-1251 xml.f blob, or None."""
    if path.casefold() != XML_MIXED.casefold() or XML_CP866_SENTENCE not in data:
        return None
    pieces = []
    for line in data.splitlines():
        if XML_CP866_SENTENCE in line:
            pieces.append(line.decode("cp866"))
        else:
            pieces.append(line.decode("cp1251"))
    text = "\n".join(pieces)
    if data.endswith(b"\n"):
        text += "\n"
    return _finish_text(path, text, from_cp1251=True)


def _decode_wfunc_mixed(path: OrigPath, data: BlobBytes) -> FileText | None:
    """CP866 comments inside the Windows-1251 wfunc.f blob, or None."""
    if path.casefold() != WFUNC_MIXED.casefold():
        return None
    if not any(sentence in data for sentence in WFUNC_CP866_LINES):
        return None
    pieces = []
    for line in data.splitlines():
        if any(sentence in line for sentence in WFUNC_CP866_LINES):
            pieces.append(line.decode("cp866"))
        else:
            pieces.append(line.decode("cp1251"))
    text = "\n".join(pieces)
    if data.endswith(b"\n"):
        text += "\n"
    return _finish_text(path, text, from_cp1251=True)


def _prepare_literals(path: OrigPath, data: BlobBytes, charset: Charset) -> FileText:
    data = _char_codes(path, data, charset)
    base = path.rsplit("/", 1)[-1].lower()
    if base == "conv.f" and charset == "cp1251":
        tables = _conv_tables(data)
        if tables is not None:
            return _finish_text(path, tables, from_cp1251=False)
    if base == "mime-decode.f":
        pieces = []
        for line in data.splitlines():
            special = _mime_line(line)
            pieces.append(special if special is not None else line.decode("cp1251"))
        text = "\n".join(pieces)
        if data.endswith(b"\n"):
            text += "\n"
        return _finish_text(path, text, from_cp1251=True)
    text = _codec(data, charset)
    return _finish_text(path, text, from_cp1251=(charset == "cp1251"))


# Space, tab, form feed (0x0C, ^L), and EOF mark (0x1A, ^Z).
TRAILING_WS = " \t\f\x1a"

# Two trailing spaces are a Markdown hard break. This is the only such case.
ANS_RANGE_LINES = (
    "  -2147483648 <= n <= 2147483647",
    "  0 <= +n <= 2147483647",
    "  0 <= u <= 4294967295",
    "  -2^63 <= d <= 2^63 - 1",
    "  0 <= +d <= 2^63 - 1",
    "  0 <= ud <= 2^64 - 1",
)


def _markdown_ranges(path: OrigPath, text: FileText) -> FileText:
    if path != "docs/ans.en.mdt":
        return text
    wanted = set(ANS_RANGE_LINES)
    lines = []
    for line in text.split("\n"):
        body = line.rstrip(TRAILING_WS)
        if body in wanted:
            line = "  - " + body
        lines.append(line)
    return "\n".join(lines)


def _finish_text(path: OrigPath, text: FileText, from_cp1251: bool) -> FileText:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _markdown_ranges(path, text)
    text = re.sub(r"[ \t\f\x1a]+\n", "\n", text)
    text = re.sub(r"[ \t\f\x1a]+\Z", "", text)
    if path.endswith("docs/HACKING.txt"):
        text = "\n".join(line for line in text.split("\n") if "./ac-lib3" not in line)
        if text and not text.endswith("\n"):
            text += "\n"
    if path.lower().endswith("486asm.txt"):
        text = text.replace("COPYASM.486", "COPYASM.txt").replace("SUPPORT.486", "SUPPORT.txt")
    if path.casefold() == "src/makefile":
        text = re.sub(r"(?m)^(common-sources\s*:=.*?) \*\.F\b", r"\1", text)
    text = re.sub(r"(\.[\\/])description(?!\.txt)\b", r"\1description.txt", text)
    text = _declarations(path, text, from_cp1251)
    if text and not text.endswith("\n"):
        text += "\n"
    return text


def _declarations(path: OrigPath, text: FileText, from_cp1251: bool) -> FileText:
    low = path.lower()
    html = low.endswith((".htm", ".html")) or path.endswith("tools/doc/parts/html_header_1")
    xmlish = low.endswith((".xml", ".xsl", ".hrc", ".hrd"))
    lines = text.split("\n")
    if html:
        head = "\n".join(lines[:15])
        head = re.sub(
            r"(?i)(charset\s*=\s*[\"']?)(windows-1251|iso-8859-1|x-sjis|cp1251)",
            r"\1UTF-8",
            head,
        )
        lines[:15] = head.split("\n")
        text = "\n".join(lines)
        if from_cp1251 and not re.search(r"(?i)charset\s*=", text):
            if re.search(r"(?i)<head\b", text):
                text = re.sub(r"(?i)(<head\b[^>]*>)", r'\1<meta charset="utf-8"/>', text, count=1)
            else:
                early = "\n".join(text.split("\n")[:5])
                if re.search(r"(?i)<html\b", early):
                    text = re.sub(r"(?i)(<html\b[^>]*>)", r'\1<meta charset="utf-8"/>', text, count=1)
    if xmlish:
        head = "\n".join(text.split("\n")[:3])
        new_head = re.sub(
            r"(?i)(encoding\s*=\s*[\"'])(?:windows-1251|cp1251|iso-8859-1|x-sjis)([\"'])",
            r"\1UTF-8\2",
            head,
        )
        rest = "\n".join(text.split("\n")[3:])
        text = new_head + ("\n" + rest if rest else "")
    if low.endswith(".xsl"):
        text = re.sub(
            r"(?i)(encoding\s*=\s*[\"'])windows-1251([\"'])",
            r"\1UTF-8\2",
            text,
        )
    if _encoding_exception(path):
        text = re.sub(r"(?i)(charset\s*=\s*[\"']?)(?:windows-1251|cp1251)", r"\1UTF-8", text)
        text = re.sub(
            r"(?i)(encoding\s*=\s*[\"'])(?:windows-1251|cp1251)([\"'])",
            r"\1UTF-8\2",
            text,
        )
        text = re.sub(r'(?i)S" (?:windows-1251|cp1251)"', 'S" UTF-8"', text)
        text = re.sub(r"(?i)>windows-1251<", ">UTF-8<", text)
    if path.casefold() == "src/spf_error_decoding.f":
        text = text.replace(
            ': ERR-CATALOG-ENCODING ( -- sd ) S" ibm866" ;',
            ': ERR-CATALOG-ENCODING ( -- sd ) S" utf-8" ;',
        )
    return text


def _encoding_exception(path: OrigPath) -> bool:
    return (
        path == "src/spf_xmlhelp.f"
        or path.startswith("devel/~ygrek/doc/docbook/")
        or path.startswith("devel/~ygrek/prog/fhlp/")
        or path == "devel/~micro/catalog/1.f"
    )


def _absolute_operand(token: IncludeOperand) -> bool:
    """A Windows disk path, or a path that starts at the filesystem root."""
    if re.match(r"^[A-Za-z]:[\\/]", token):
        return True
    return token.startswith(("\\", "/"))


def rewrite_includes(text: FileText, lists: Lists | None = None) -> FileText:
    """Spell a path lexeme when it is one this rewrite stores."""
    chosen = lists or Lists()

    def sub_token(token: IncludeOperand) -> IncludeOperand:
        if _absolute_operand(token):
            return token
        raw = token.replace("\\", "/")
        if not raw or raw.startswith(("http://", "https://")):
            return token
        tilde = raw.startswith("~")
        repo = "devel/" + raw if tilde else raw
        stored = operand_lookup(chosen, repo)
        if stored is None or ("/" not in raw and "/" in stored):
            return token
        if tilde and stored.startswith("devel/"):
            stored = stored[len("devel/"):]
        return stored

    def s_repl(match: re.Match[str]) -> str:
        return match.group(1) + sub_token(match.group(2)) + match.group(3)

    def req_repl(match: re.Match[str]) -> str:
        return match.group(1) + sub_token(match.group(2))

    text = PATH_LEXEME.sub(lambda match: sub_token(match.group(1)), text)
    # These three patterns are not needed. A path lexeme covers INCLUDE, REQUIRE, and S".
    # text = INCLUDE_S.sub(s_repl, text)
    # text = INCLUDE_REQ.sub(req_repl, text)
    # text = INCLUDE_INC.sub(req_repl, text)
    return text


_RCS_BARE = {
    "Date": re.compile(r"\$Date\$"),
    "Revision": re.compile(r"\$Revision\$"),
    "Id": re.compile(r"\$Id\$"),
}
_RCS_EXPANDED = {
    "Date": re.compile(r"\$Date: [^\n$]*\$"),
    "Revision": re.compile(r"\$Revision: [^\n$]*\$"),
    "Id": re.compile(r"\$Id: [^\n$]*\$"),
}


def expand_rcs(text: FileText, filename: NewPath, when: StampRcs, author: AuthorName, short_hash: ShortHash, previous: FileText = "") -> FileText:
    """Expand every bare keyword. Reuse the parent's first value when it has one."""
    fresh = {
        "Date": f"$Date: {when} $",
        "Revision": f"$Revision: {short_hash} $",
        "Id": f"$Id: {filename},v {short_hash} {when} {author} Exp $",
    }
    for name, bare in _RCS_BARE.items():
        found = _RCS_EXPANDED[name].search(previous or "")
        value = found.group(0) if found else fresh[name]
        text = bare.sub(value, text)
    return text


def author_stamp_rcs(author_date: AuthorDate | bytes) -> StampRcs:
    if isinstance(author_date, bytes):
        author_date = author_date.decode("ascii")
    stamp = int(author_date.split()[0])
    return datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y/%m/%d %H:%M:%S")


def decode_message(message: MessageText | MessageBytes) -> MessageText:
    if isinstance(message, str):
        message = message.encode("utf-8")
    try:
        return message.decode("utf-8")
    except UnicodeDecodeError:
        try:
            return message.decode("cp1251")
        except UnicodeDecodeError as exc:
            raise Stop("commit message is neither UTF-8 nor Windows-1251") from exc


_MESSAGE_PATH = PATH_LEXEME
_BARE_FILE = re.compile(r"(?<![\w./\\])([A-Za-z0-9_+-]+\.[A-Za-z0-9]{1,4})(?![\w.])")
_BARE_EXT = {
    "f", "fth", "4th", "txt", "doc", "htm", "html", "h", "err", "seq", "486", "rc", "xsl", "xml", "mdt",
}


def _message_token(lists: Lists, token: str) -> str | None:
    if _absolute_operand(token) or token.startswith(("http://", "https://", "//")):
        return None
    raw = token.replace("\\", "/")
    tilde = raw.startswith("~")
    repo = "devel/" + raw if tilde else raw
    stored = message_spelling(lists, repo)
    if stored is None:
        return None
    if tilde and stored.startswith("devel/"):
        stored = stored[len("devel/"):]
    if stored == token:
        return None
    return stored


def rewrite_message(message: MessageText | MessageBytes, lists: Lists | None = None) -> MessageBytes:
    text = decode_message(message)
    if "FEA src -- auto-select error messages language" in text:
        text = text.replace("ibm866", "utf-8")
    text = text.replace("ac-lib3/", "devel/~ac/lib/")
    chosen = lists or Lists()
    frozen_base = {path.rsplit("/", 1)[-1] for path in chosen.frozen}
    explicit_base: dict[str, str] = {}
    for old, new in chosen.explicit.items():
        old_base = old.rsplit("/", 1)[-1]
        new_base = new.rsplit("/", 1)[-1]
        if old_base in explicit_base and explicit_base[old_base] != new_base:
            raise Stop(f"commit message basename would be rewritten two ways: {old_base}")
        explicit_base[old_base] = new_base

    def path_repl(match: re.Match[str]) -> str:
        token = match.group(1)
        spelled = _message_token(chosen, token)
        return spelled if spelled is not None else token

    text = _MESSAGE_PATH.sub(path_repl, text)

    def bare_repl(match: re.Match[str]) -> str:
        token = match.group(1)
        if token in frozen_base or token.lower().endswith((".exe", ".dll")):
            return token
        if token in explicit_base:
            return explicit_base[token]
        ext = token.rpartition(".")[2]
        if ext.lower() not in _BARE_EXT:
            return token
        return _rename_basename(chosen, token, token)

    text = _BARE_FILE.sub(bare_repl, text)
    return text.encode("utf-8")
