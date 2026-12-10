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
"""Write a small ELF file for the tests of the name dictionary."""

from __future__ import annotations

import struct


def make_elf(sections: dict, bits: int = 64, big: bool = False) -> bytes:
    """Return an ELF file with the sections SECTIONS (name -> bytes), in
    this order, after the null section and before the section name table."""
    end = ">" if big else "<"
    names = b"\x00"
    name_at = {}
    for name in [*sections, ".shstrtab"]:
        name_at[name] = len(names)
        names += name.encode() + b"\x00"
    header_size = 64 if bits == 64 else 52
    entry_size = 64 if bits == 64 else 40
    body = b""
    entries = [(0, 0, 0, 0)]
    for name, data in [*sections.items(), (".shstrtab", names)]:
        entries.append((name_at[name], 3 if name == ".shstrtab" else 1, header_size + len(body), len(data)))
        body += data
    shoff = header_size + len(body)
    ident = b"\x7fELF" + bytes([2 if bits == 64 else 1, 2 if big else 1, 1]) + b"\x00" * 9
    word = "Q" if bits == 64 else "I"
    header = ident + struct.pack(
        f"{end}HHI{word}{word}{word}IHHHHHH",
        2, 62, 1, 0, 0, shoff, 0, header_size, 0, 0, entry_size, len(entries), len(entries) - 1,
    )  # fmt: skip
    table = b""
    for name, kind, offset, size in entries:
        table += struct.pack(
            f"{end}II{word}{word}{word}{word}II{word}{word}", name, kind, 0, 0, offset, size, 0, 0, 1, 0
        )
    return header + body + table
