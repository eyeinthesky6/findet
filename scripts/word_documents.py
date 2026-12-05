#!/usr/bin/env python3
"""Read the main-body text of Word documents in document order, using only the standard library.

Covers Office Open XML `.docx`/`.docm` packages and legacy binary `.doc` files (Word 97-2003).
Nothing in a document is executed, rendered or opened beyond its text: macro, ActiveX, OLE and
embedded-object parts are never read. A paragraph becomes one line. A table row in `.docx`/`.docm`
becomes one line whose cells are joined with " | ". Legacy `.doc` table layout is recovered from the
text marks alone, so its rows can split or merge; no text is dropped. Headers, footers, footnotes and
comments are not part of the main body and are left out.
"""

from __future__ import annotations

import struct
import xml.etree.ElementTree as ET  # nosec B405
import zipfile
from functools import lru_cache
from pathlib import Path

from finmath import FinDataError, clean_text_cell
from security_guard import (
    MAX_ZIP_MEMBER_XML_BYTES,
    reject_unsafe_xml_declarations,
    scan_zip_archive_safety,
    validate_safe_input_file,
)

WORD_SUFFIXES = frozenset({".docx", ".docm"})
LEGACY_WORD_SUFFIX = ".doc"
OLE_COMPOUND_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"

# Transitional and Strict Office Open XML both occur in real files.
_W_NAMESPACES = frozenset(
    {
        "http://schemas.openxmlformats.org/wordprocessingml/2006/main",
        "http://purl.oclc.org/ooxml/wordprocessingml/main",
    }
)
_MC_NAMESPACES = frozenset(
    {
        "http://schemas.openxmlformats.org/markup-compatibility/2006",
        "http://purl.oclc.org/ooxml/markup-compatibility/2006",
    }
)
_CELL_SEPARATOR = " | "

_FREE_SECTOR = 0xFFFFFFFF
_END_OF_CHAIN = 0xFFFFFFFE
_MAX_CHAIN_SECTORS = 2_000_000
_MAX_DIFAT_SECTORS = 100_000


# --------------------------------------------------------------------------- Office Open XML


def _split_tag(tag: str) -> tuple[str, str]:
    """Return the namespace URI and local name of an ElementTree tag."""
    if tag.startswith("{"):
        uri, separator, local = tag[1:].partition("}")
        if separator:
            return uri, local
    return "", tag


def _is_word(element: ET.Element, local: str) -> bool:
    uri, name = _split_tag(element.tag)
    return uri in _W_NAMESPACES and name == local


def _read_zip_member(zf: zipfile.ZipFile, member: str, label: str) -> bytes:
    """Read one bounded archive member after the whole archive passed the zip-bomb and XXE screen."""
    info = zf.getinfo(member)
    if info.file_size > MAX_ZIP_MEMBER_XML_BYTES:
        raise FinDataError(
            f"[UNSAFE_ZIP_BOMB] Archive member '{member}' uncompressed size ({info.file_size} bytes) "
            f"exceeds the {MAX_ZIP_MEMBER_XML_BYTES}-byte safety limit."
        )
    with zf.open(info, "r") as handle:
        data = handle.read(MAX_ZIP_MEMBER_XML_BYTES + 1)
    if len(data) > MAX_ZIP_MEMBER_XML_BYTES:
        raise FinDataError(f"[UNSAFE_ZIP_BOMB] Archive member '{member}' exceeded the {MAX_ZIP_MEMBER_XML_BYTES}-byte decompression limit.")
    reject_unsafe_xml_declarations(data, f"{label}:{member}", error_cls=FinDataError)
    return data


def _docx_paragraph_blocks(paragraph: ET.Element) -> list[str | list[str]]:
    """Return the lines of one paragraph (split at explicit breaks), then any text box anchored in it.

    Text inside a markup-compatibility fallback is skipped because it repeats the choice branch.
    Deleted text, field codes and symbol-font characters are not `w:t` runs and are left out.
    """
    raw_lines: list[str] = []
    buffer: list[str] = []
    anchored: list[str | list[str]] = []

    def flush() -> None:
        raw_lines.append("".join(buffer))
        buffer.clear()

    def walk(element: ET.Element) -> None:
        for child in element:
            uri, local = _split_tag(child.tag)
            if uri in _MC_NAMESPACES and local == "Fallback":
                continue
            if uri in _W_NAMESPACES:
                if local == "t":
                    buffer.append(child.text or "")
                    continue
                if local in {"tab", "ptab"}:
                    buffer.append("\t")
                    continue
                if local in {"br", "cr"}:
                    flush()
                    continue
                if local == "noBreakHyphen":
                    buffer.append("\u2011")
                    continue
                if local == "txbxContent":
                    anchored.extend(_docx_block_sequence(child))
                    continue
            walk(child)

    walk(paragraph)
    flush()
    lines: list[str | list[str]] = []
    for raw_line in raw_lines:
        lines.extend(clean_text_cell(part) for part in raw_line.split("\n"))
    return lines + anchored


def _docx_cell_text(cell: ET.Element) -> str:
    """Join the paragraphs of a table cell with " / ", flattening any nested table rows."""
    parts: list[str] = []
    for child in cell:
        if not _is_word(child, "p") and not _is_word(child, "tbl"):
            continue
        for block in _docx_paragraph_blocks(child) if _is_word(child, "p") else _docx_table_rows(child):
            parts.append(block if isinstance(block, str) else _CELL_SEPARATOR.join(block))
    return clean_text_cell(" / ".join(part for part in parts if part))


def _docx_table_rows(table: ET.Element) -> list[list[str]]:
    rows: list[list[str]] = []
    for row in table:
        if not _is_word(row, "tr"):
            continue
        cells = [_docx_cell_text(cell) for cell in row if _is_word(cell, "tc")]
        if cells:
            rows.append(cells)
    return rows


def _docx_block_sequence(container: ET.Element) -> list[str | list[str]]:
    """Return paragraphs and table rows in document order, stepping into content controls."""
    blocks: list[str | list[str]] = []
    for child in container:
        uri, local = _split_tag(child.tag)
        if uri in _MC_NAMESPACES and local == "AlternateContent":
            for choice in child:
                if _split_tag(choice.tag)[1] == "Choice":
                    blocks.extend(_docx_block_sequence(choice))
            continue
        if uri not in _W_NAMESPACES:
            continue
        if local == "p":
            blocks.extend(_docx_paragraph_blocks(child))
        elif local == "tbl":
            rows = _docx_table_rows(child)
            if rows:
                blocks.extend(rows)
        elif local == "customXml":
            blocks.extend(_docx_block_sequence(child))
        elif local == "sdt":
            for content in child:
                if _is_word(content, "sdtContent"):
                    blocks.extend(_docx_block_sequence(content))
    return blocks


def _read_ooxml_blocks(path: Path) -> tuple[list[str | list[str]], list[str]]:
    warnings = scan_zip_archive_safety(path, allow_macros_readonly=True, error_cls=FinDataError)
    with zipfile.ZipFile(path, "r") as zf:
        if "word/document.xml" not in zf.namelist():
            raise FinDataError(
                f"[INVALID_WORD_FILE] '{path.name}' is a ZIP package without a Word main document part (word/document.xml)."
            )
        xml_bytes = _read_zip_member(zf, "word/document.xml", path.name)
        reject_unsafe_xml_declarations(xml_bytes, path.name, error_cls=FinDataError)
        root = ET.fromstring(xml_bytes)  # nosec B314
    body = next((element for element in root if _is_word(element, "body")), None)
    if body is None:
        raise FinDataError(f"[INVALID_WORD_FILE] Word document '{path.name}' has no document body.")
    try:
        return _docx_block_sequence(body), warnings
    except RecursionError as exc:
        raise FinDataError(f"[INVALID_WORD_FILE] Word document '{path.name}' is nested too deeply to read safely.") from exc


# --------------------------------------------------------------------------- Legacy binary .doc


def _u16(buffer: bytes, offset: int) -> int:
    return struct.unpack_from("<H", buffer, offset)[0]


def _u32(buffer: bytes, offset: int) -> int:
    return struct.unpack_from("<I", buffer, offset)[0]


def _corrupt(label: str, detail: str) -> FinDataError:
    return FinDataError(f"[INVALID_WORD_FILE] Legacy Word document '{label}' is damaged or uses an unsupported layout ({detail}).")


def read_ole_streams(raw: bytes, label: str) -> dict[str, bytes]:
    """Return every stream of an OLE compound file under its lower-case directory name.

    Streams smaller than the mini-stream cutoff live in the root entry's mini stream; larger ones
    occupy regular sectors. Any broken sector chain is refused rather than read partially.
    """
    if len(raw) < 512 or raw[:8] != OLE_COMPOUND_MAGIC:
        raise FinDataError(f"[INVALID_WORD_FILE] '{label}' is not an OLE compound file.")
    sector_shift, mini_shift = _u16(raw, 30), _u16(raw, 32)
    if sector_shift not in (9, 12) or mini_shift != 6:
        raise _corrupt(label, f"unexpected sector shifts {sector_shift}/{mini_shift}")
    sector_size, mini_size = 1 << sector_shift, 1 << mini_shift
    sector_count = (len(raw) - 512) // sector_size

    def sector(index: int) -> bytes:
        if index >= sector_count:
            raise _corrupt(label, "sector reference beyond end of file")
        start = 512 + index * sector_size
        return raw[start : start + sector_size]

    def chain(start: int, table: list[int]) -> list[int]:
        sectors: list[int] = []
        seen: set[int] = set()
        current = start
        while current != _END_OF_CHAIN:
            if current >= len(table) or current in seen:
                raise _corrupt(label, "broken sector chain")
            seen.add(current)
            sectors.append(current)
            current = table[current]
            if len(sectors) > _MAX_CHAIN_SECTORS:
                raise _corrupt(label, "sector chain exceeds safety limit")
        return sectors

    difat = [_u32(raw, 76 + 4 * index) for index in range(109)]
    next_difat, hops = _u32(raw, 68), 0
    while next_difat not in (_END_OF_CHAIN, _FREE_SECTOR):
        data = sector(next_difat)
        difat.extend(_u32(data, 4 * index) for index in range(sector_size // 4 - 1))
        next_difat = _u32(data, sector_size - 4)
        hops += 1
        if hops > _MAX_DIFAT_SECTORS:
            raise _corrupt(label, "FAT index chain exceeds safety limit")
    fat_sectors = [entry for entry in difat if entry != _FREE_SECTOR][:_u32(raw, 44)]
    fat: list[int] = []
    for fat_sector in fat_sectors:
        data = sector(fat_sector)
        fat.extend(_u32(data, 4 * index) for index in range(sector_size // 4))

    directory = b"".join(sector(index) for index in chain(_u32(raw, 48), fat))
    entries: list[tuple[str, int, int, int]] = []
    try:
        for offset in range(0, len(directory) - 127, 128):
            entry = directory[offset : offset + 128]
            kind = entry[66]
            if kind == 0:
                continue
            name_length = _u16(entry, 64)
            name = entry[: name_length - 2].decode("utf-16-le") if 2 <= name_length <= 64 else ""
            entries.append((name, kind, _u32(entry, 116), _u32(entry, 120) | (_u32(entry, 124) << 32)))
    except UnicodeDecodeError as exc:
        raise _corrupt(label, "unreadable directory name") from exc
    root = next((item for item in entries if item[1] == 5), None)
    if root is None:
        raise _corrupt(label, "no root storage")

    mini_stream = b"".join(sector(index) for index in chain(root[2], fat))[: root[3]]
    mini_fat_raw = b"".join(sector(index) for index in chain(_u32(raw, 60), fat))
    mini_fat = [_u32(mini_fat_raw, 4 * index) for index in range(len(mini_fat_raw) // 4)]
    cutoff = _u32(raw, 56)

    def mini_sector(index: int) -> bytes:
        data = mini_stream[index * mini_size : (index + 1) * mini_size]
        if len(data) != mini_size:
            raise _corrupt(label, "mini-sector reference beyond the mini stream")
        return data

    streams: dict[str, bytes] = {}
    for name, kind, start, size in entries:
        key = name.lower()
        if kind != 2 or key in streams:
            continue
        if size == 0:
            streams[key] = b""
            continue
        if size < cutoff:
            data = b"".join(mini_sector(index) for index in chain(start, mini_fat))
        else:
            data = b"".join(sector(index) for index in chain(start, fat))
        if len(data) < size:
            raise _corrupt(label, f"stream '{name}' is shorter than its declared size")
        streams[key] = data[:size]
    return streams


@lru_cache(maxsize=1)
def _cp1252_map() -> str:
    """Translation table for compressed pieces: Windows-1252, keeping its five undefined bytes as controls."""
    chars: list[str] = []
    for value in range(256):
        try:
            chars.append(bytes((value,)).decode("cp1252"))
        except UnicodeDecodeError:
            chars.append(chr(value))
    return "".join(chars)


def _legacy_word_pieces(word: bytes, table: bytes, label: str) -> list[tuple[bytes, bool]]:
    """Return the main-document text pieces of a Word 97-2003 file from its piece table (bytes, is_8_bit)."""
    if len(word) < 0x1AA or _u16(word, 0) != 0xA5EC:
        raise _corrupt(label, "no Word 97-2003 header")
    if _u16(word, 2) < 0x00C1:
        raise FinDataError(
            f"[LEGACY_WORD_UNSUPPORTED] '{label}' was saved by Word 95 or earlier. FinDet cannot read that format; "
            "ask for the file re-saved as .docx or exported as PDF."
        )
    flags = _u16(word, 0x0A)
    if flags & 0x0100 or flags & 0x8000:
        raise _password_protected(label)
    if _u16(word, 152) <= 33:
        raise _corrupt(label, "no piece table in the file information block")

    main_characters = _u32(word, 0x4C)
    clx_offset, clx_length = _u32(word, 0x01A2), _u32(word, 0x01A6)
    if clx_length == 0 or clx_offset + clx_length > len(table):
        raise _corrupt(label, "piece table outside the table stream")
    clx = table[clx_offset : clx_offset + clx_length]
    position = 0
    while position < len(clx) and clx[position] == 0x01:
        if position + 3 > len(clx):
            raise _corrupt(label, "truncated piece table")
        position += 3 + _u16(clx, position + 1)
    if position + 5 > len(clx) or clx[position] != 0x02:
        raise _corrupt(label, "missing piece-table descriptor")
    length = _u32(clx, position + 1)
    plc = clx[position + 5 : position + 5 + length]
    if length < 16 or (length - 4) % 12 or len(plc) != length:
        raise _corrupt(label, "malformed piece table")
    count = (length - 4) // 12
    positions = [_u32(plc, 4 * index) for index in range(count + 1)]
    if positions[0] != 0 or positions[-1] < main_characters or any(later < earlier for earlier, later in zip(positions, positions[1:])):
        raise _corrupt(label, "piece positions are not increasing")

    pieces: list[tuple[bytes, bool]] = []
    remaining = main_characters
    for index in range(count):
        descriptor = plc[4 * (count + 1) + 8 * index : 4 * (count + 1) + 8 * index + 8]
        address = _u32(descriptor, 2)
        is_8_bit = bool(address & 0x40000000)
        start = (address & 0x3FFFFFFF) // 2 if is_8_bit else address & 0x3FFFFFFF
        take = min(positions[index + 1] - positions[index], remaining)
        remaining -= take
        size = take if is_8_bit else 2 * take
        if start + size > len(word):
            raise _corrupt(label, "text piece outside the WordDocument stream")
        pieces.append((word[start : start + size], is_8_bit))
        if remaining <= 0:
            break
    return pieces


def _legacy_word_text(word: bytes, table: bytes, label: str) -> str:
    """Decode the main-document text; adjacent 16-bit pieces are decoded together so surrogate pairs survive."""
    chunks: list[str] = []
    pending_utf16 = bytearray()
    try:
        for data, is_8_bit in _legacy_word_pieces(word, table, label):
            if is_8_bit:
                if pending_utf16:
                    chunks.append(bytes(pending_utf16).decode("utf-16-le"))
                    pending_utf16.clear()
                chunks.append(data.decode("latin-1").translate(_cp1252_map()))
            else:
                pending_utf16.extend(data)
        if pending_utf16:
            chunks.append(bytes(pending_utf16).decode("utf-16-le"))
    except UnicodeDecodeError as exc:
        raise _corrupt(label, "undecodable text piece") from exc
    return "".join(chunks)


def _legacy_word_lines(text: str) -> list[str]:
    """Split the Word binary character stream into lines.

    Paragraph marks end a paragraph. Cell marks separate cells with " | "; because a row always ends
    with its last cell mark followed by the row mark, a mark that follows another mark ends the line.
    Field codes (between 0x13 and 0x14) are dropped and their results kept.
    """
    lines: list[str] = []
    buffer: list[str] = []
    fields: list[bool] = []
    after_cell_mark = False

    def end_line() -> None:
        raw = "".join(buffer)
        while raw.endswith(_CELL_SEPARATOR):
            raw = raw[: -len(_CELL_SEPARATOR)]
        lines.append(clean_text_cell(raw))
        buffer.clear()

    for char in text:
        if char == "\x13":
            fields.append(False)
            continue
        if char == "\x14":
            if fields:
                fields[-1] = True
            continue
        if char == "\x15":
            if fields:
                fields.pop()
            continue
        if fields and not all(fields):
            continue
        if char == "\x07":
            if after_cell_mark:
                end_line()
            else:
                buffer.append(_CELL_SEPARATOR)
            after_cell_mark = True
            continue
        after_cell_mark = False
        if char in "\r\n\v\f":
            end_line()
        elif char == "\x1e":
            buffer.append("\u2011")
        elif char == "\t":
            buffer.append("\t")
        elif ord(char) >= 0x20:
            buffer.append(char)
    end_line()
    return lines


def _password_protected(label: str) -> FinDataError:
    return FinDataError(
        f"[PASSWORD_PROTECTED_WORD] Word document '{label}' is password-protected. FinDet cannot open password-protected Word files; "
        "ask for an unlocked copy or a PDF export."
    )


def _read_legacy_blocks(path: Path) -> tuple[list[str | list[str]], list[str]]:
    with open(path, "rb") as handle:
        raw = handle.read()
    streams = read_ole_streams(raw, path.name)
    if "encryptioninfo" in streams:
        raise _password_protected(path.name)
    if "worddocument" not in streams:
        raise FinDataError(f"[INVALID_WORD_FILE] '{path.name}' is an OLE compound file without a Word document stream.")
    warnings: list[str] = []
    if streams.keys() & {"macros", "vba", "_vba_project"}:
        warnings.append(f"Legacy Word document '{path.name}' contains a VBA macro storage; FinDet read text only and ignored executable streams.")
    if "objectpool" in streams:
        warnings.append(f"Legacy Word document '{path.name}' contains embedded objects; FinDet did not open them.")
    word = streams["worddocument"]
    table = streams.get("1table" if len(word) >= 0x1AA and _u16(word, 0x0A) & 0x0200 else "0table")
    if table is None:
        raise _corrupt(path.name, "table stream missing")
    legacy_blocks: list[str | list[str]] = list(_legacy_word_lines(_legacy_word_text(word, table, path.name)))
    return legacy_blocks, warnings


# --------------------------------------------------------------------------- Public interface


def read_word_blocks(path: Path) -> tuple[list[str | list[str]], list[str]]:
    """Return the main-body content of a Word file in document order, plus security warnings.

    Each item is a paragraph line (`str`) or a table row (list of cell strings). Macro and embedded
    object parts are reported in the warnings and never opened.
    """
    source = validate_safe_input_file(path, error_cls=FinDataError)
    with open(source, "rb") as handle:
        head = handle.read(8)
    if head.startswith(b"PK\x03\x04"):
        return _read_ooxml_blocks(source)
    if head == OLE_COMPOUND_MAGIC:
        return _read_legacy_blocks(source)
    raise FinDataError(
        f"[WORD_UNRECOGNIZED] '{source.name}' is not a Word document: it is neither an Office Open XML package nor a "
        "legacy Word binary file. Ask for the original .docx/.doc file or a PDF/CSV export."
    )


def block_text(block: str | list[str]) -> str:
    """Return the one-line text of a block: paragraphs unchanged, table rows with cells joined by " | "."""
    if isinstance(block, str):
        return block
    cells = list(block)
    while cells and not cells[-1]:
        cells.pop()
    return _CELL_SEPARATOR.join(cells)


def word_rows_for_intake(blocks: list[str | list[str]]) -> tuple[str, list[tuple[int | str, list[str]]]]:
    """Return (mode, rows) for `map_table.py`: table rows when tables dominate, otherwise one row per line.

    The `Line` number in line mode is the block's position in the document, the same number used by
    document evidence citations, so a mapped row and a cited line refer to the same paragraph.
    """
    table_rows: list[tuple[int, int, list[str]]] = []
    table_no = row_no = 0
    in_table = False
    for block in blocks:
        if not isinstance(block, list):
            in_table = False
            continue
        if not in_table:
            table_no += 1
            row_no = 0
            in_table = True
        row_no += 1
        if any(block):
            table_rows.append((table_no, row_no, block))
    multi_column = sum(1 for _, _, cells in table_rows if len([cell for cell in cells if cell]) >= 2)
    paragraphs = sum(1 for block in blocks if isinstance(block, str) and block.strip())
    if len(table_rows) >= 2 and multi_column >= 2 and len(table_rows) * 3 >= paragraphs:
        rows: list[tuple[int | str, list[str]]] = []
        for table_no, row_no, cells in table_rows:
            trimmed = list(cells)
            while trimmed and not trimmed[-1]:
                trimmed.pop()
            rows.append((f"t{table_no}-r{row_no}", trimmed))
        return "word_tables", rows
    lines = [(index, block_text(block)) for index, block in enumerate(blocks, 1)]
    line_rows: list[tuple[int | str, list[str]]] = [(1, ["Line", "Text"])]
    line_rows.extend((index, [str(index), text]) for index, text in lines if text)
    return "word_lines", line_rows
