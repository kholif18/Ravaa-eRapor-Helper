#!/usr/bin/env python3
"""Anotasi objdump: sertakan string untuk instruksi lea rip-relative.

Panjang string diambil dari instruksi mov <reg>,0xNN berikutnya (konvensi Go:
lea ptr / mov len). Fallback: baca sampai NUL (maks 300).
"""
import re, sys, struct

EXE = '/home/trixie/Downloads/BagMedia_eRapor_Helper_v2.20/BagMedia_eRapor_Helper_v2.20.exe'
data = open(EXE, 'rb').read()

e_lfanew = struct.unpack_from('<I', data, 0x3C)[0]
coff = e_lfanew + 4
nsec = struct.unpack_from('<H', data, coff + 2)[0]
opt_size = struct.unpack_from('<H', data, coff + 16)[0]
sectab = coff + 20 + opt_size
sections = []
for i in range(nsec):
    off = sectab + i * 40
    vsize, va, rawsize, rawptr = struct.unpack_from('<IIII', data, off + 8)
    sections.append((va, vsize, rawptr, rawsize))

def va2off(va):
    rva = va - 0x140000000
    for sva, vsize, rawptr, rawsize in sections:
        if sva <= rva < sva + max(vsize, rawsize):
            d = rva - sva
            if d < rawsize:
                return rawptr + d
    return None

def getstr(va, ln=None):
    off = va2off(va)
    if off is None:
        return None
    if ln is None:
        s = data[off:off + 300]
        n = s.find(b'\0')
        if 0 <= n:
            s = s[:n]
    else:
        if ln > 400:
            return None
        s = data[off:off + ln]
    return ''.join(chr(c) if 32 <= c < 127 else f'\\x{c:02x}' for c in s)

LEA = re.compile(r'lea\s+(\w+),\[rip\+[0-9a-fx]+\]\s*#\s*0x([0-9a-f]+)')
MOVLEN = re.compile(r'mov\s+.*,0x([0-9a-f]+)$')

lines = sys.stdin.read().split('\n')
out = []
for i, line in enumerate(lines):
    m = LEA.search(line)
    if m:
        va = int(m.group(2), 16)
        exact = None
        for j in range(i + 1, min(i + 5, len(lines))):
            mm = MOVLEN.search(lines[j].strip())
            if mm:
                v = int(mm.group(1), 16)
                if 1 <= v <= 400:
                    exact = v
                break
        s = getstr(va, exact)
        if not s:
            s = getstr(va, None)
        if s:
            line += f"  ; STR '{s[:400]}'"
    out.append(line)
print('\n'.join(out))
