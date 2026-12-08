#!/usr/bin/env python3
"""Buat analysis/strings_full.txt: semua lea rip-relative di backend_dis.txt
dengan string LENGKAP (panjang dari instruksi mov reg,0xLEN berikutnya)."""
import re, struct, sys

EXE = '/home/trixie/Downloads/BagMedia_eRapor_Helper_v2.20/BagMedia_eRapor_Helper_v2.20.exe'
DIS = '/home/trixie/Projects/bagmedia-erapor-web/analysis/backend_dis.txt'
OUT = '/home/trixie/Projects/bagmedia-erapor-web/analysis/strings_full.txt'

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
        if sva <= rva < sva + max(vsize, rawsize) and rva - sva < rawsize:
            return rawptr + (rva - sva)
    return None

LEA = re.compile(r'^\s+([0-9a-f]+):\s+.*lea\s+\w+,\[rip\+0x[0-9a-f]+\]\s+#\s+0x([0-9a-f]+)')
MOV = re.compile(r'^\s+([0-9a-f]+):\s+.*\bmov\s+\w+,0x([0-9a-f]+)\s*$')
COMMENT = re.compile(r"; STR '(.*)'$")

lines = open(DIS).read().split('\n')
out = []
for i, line in enumerate(lines):
    m = LEA.search(line)
    if not m:
        continue
    instr_va = int(m.group(1), 16)
    va = int(m.group(2), 16)
    off = va2off(va)
    if off is None:
        continue
    ln = None
    for j in list(range(i - 3, i)) + list(range(i + 1, min(i + 6, len(lines)))):
        if j < 0 or j >= len(lines):
            continue
        mm = MOV.match(lines[j])
        if mm:
            v = int(mm.group(2), 16)
            if 1 <= v <= 20000:
                cand = data[off:off + v]
                # validasi: kandidat harus mayoritas printable
                if sum(1 for c in cand if 32 <= c < 127 or c in (9, 10, 13)) > 0.9 * v:
                    ln = v
                    break
    off = va2off(va)
    if off is None:
        continue
    if ln is None:
        # fallback: sampai NUL
        end = data.find(b'\0', off, off + 8000)
        ln = (end - off) if end != -1 else 200
    if ln > 20000:
        continue
    raw = data[off:off + ln]
    try:
        txt = raw.decode('utf-8')
    except UnicodeDecodeError:
        txt = raw.decode('latin1')
    # hanya tulis yang mengandung karakter bermakna (SQL/pesan/JSON)
    if any(k in txt for k in ('SELECT', 'UPDATE', 'INSERT', 'DELETE', 'json:', 'WHERE', 'FROM', 'nama', 'tidak', 'Gagal', 'Berhasil', 'message', 'level')):
        out.append(f'--- instr 0x{instr_va:x} -> VA 0x{va:x} len={ln}')
        out.append(txt)
open(OUT, 'w').write('\n'.join(out))
print(f'{len(out)//2} string ditulis ke {OUT}')
