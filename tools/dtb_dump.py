#!/usr/bin/env python3
"""Minimal flattened-device-tree reader.

Usage:
    python3 tools/dtb_dump.py <file.dtb> [substring]

Prints every node whose path contains the substring together with its
properties.  Only the subset of the FDT format used by the device trees in
artifacts/ is supported (no overlay support, no memreserve decoding).
"""
import struct
import sys

FDT_BEGIN_NODE = 1
FDT_END_NODE = 2
FDT_PROP = 3
FDT_NOP = 4
FDT_END = 9


def parse(path):
    data = open(path, "rb").read()
    magic = struct.unpack(">I", data[:4])[0]
    if magic != 0xD00DFEED:
        raise SystemExit("%s: not a flattened device tree (magic %08x)" % (path, magic))
    header = struct.unpack(">9I", data[4:40])
    off_struct, off_strings = header[1], header[2]
    size_strings, size_struct = header[7], header[8]
    strings = data[off_strings:off_strings + size_strings]

    def sstr(off):
        end = strings.index(b"\0", off)
        return strings[off:end].decode("utf-8", "replace")

    pos = off_struct
    end_pos = off_struct + size_struct
    stack = []
    props = {}
    nodes = []
    while pos < end_pos:
        tok = struct.unpack(">I", data[pos:pos + 4])[0]
        pos += 4
        if tok == FDT_BEGIN_NODE:
            stop = data.index(b"\0", pos)
            name = data[pos:stop].decode("utf-8", "replace")
            pos = (stop + 1 + 3) & ~3
            stack.append(name)
            props = {}
        elif tok == FDT_END_NODE:
            nodes.append((list(stack), props))
            props = {}
            if stack:
                stack.pop()
        elif tok == FDT_PROP:
            length, noff = struct.unpack(">II", data[pos:pos + 8])
            pos += 8
            value = data[pos:pos + length]
            pos += length
            pos = (pos + 3) & ~3
            props.setdefault(sstr(noff), []).append(value)
        elif tok == FDT_NOP:
            continue
        elif tok == FDT_END:
            break
        else:
            raise SystemExit("unknown FDT token %d at 0x%x" % (tok, pos - 4))
    return nodes


def cells(blob):
    count = len(blob) // 4
    return list(struct.unpack(">%dI" % count, blob[:count * 4]))


def strings_of(blob):
    return [p.decode("utf-8", "replace") for p in blob.split(b"\0") if p]


def main(argv):
    if len(argv) < 2:
        raise SystemExit(__doc__)
    path = argv[1]
    needle = argv[2].lower() if len(argv) > 2 else ""
    for stack, props in parse(path):
        full = "/" + "/".join(stack)
        if needle and needle not in full.lower():
            continue
        print(full)
        for key, values in props.items():
            if key in ("reg", "ranges"):
                for value in values:
                    print("    %s = %s" % (key, " ".join(hex(c) for c in cells(value))))
            elif key in ("compatible", "clock-names", "interrupt-names"):
                for value in values:
                    print("    %s = %s" % (key, ", ".join(strings_of(value))))
            else:
                for value in values:
                    printable = "".join(chr(b) if 32 <= b < 127 else "." for b in value)
                    print("    %s = [%d] %s" % (key, len(value), printable))


if __name__ == "__main__":
    main(sys.argv)
