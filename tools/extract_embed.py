#!/usr/bin/env python3
"""Ekstrak file frontend dari embed.FS (Go) di dalam BagMedia_eRapor_Helper_v2.20.exe.

embed.file = {name string; data string; hash [16]byte} (48 byte):
  +0  name.ptr (VA)  +8 name.len  +16 data.ptr (VA)  +24 data.len  +32 hash
Nama file tersimpan sebagai string Go tanpa NUL (berdempetan), jadi wajib
mengambil panjang dari tabel struct-nya.
"""
import re, struct, sys, os

EXE = '/home/trixie/Downloads/BagMedia_eRapor_Helper_v2.20/BagMedia_eRapor_Helper_v2.20.exe'
OUT = '/home/trixie/Projects/bagmedia-erapor-web/static'

data = open(EXE, 'rb').read()

# --- PE sections: VA <-> file offset ---
e_lfanew = struct.unpack_from('<I', data, 0x3C)[0]
coff = e_lfanew + 4
nsec = struct.unpack_from('<H', data, coff + 2)[0]
opt_size = struct.unpack_from('<H', data, coff + 16)[0]
opt = coff + 20
assert struct.unpack_from('<H', data, opt)[0] == 0x20B
sectab = opt + opt_size
sections = []
for i in range(nsec):
    off = sectab + i * 40
    name = data[off:off + 8].rstrip(b'\0').decode()
    vsize, va, rawsize, rawptr = struct.unpack_from('<IIII', data, off + 8)
    sections.append((name, va, vsize, rawptr, rawsize))

def off2va(off):
    for name, sva, vsize, rawptr, rawsize in sections:
        if rawptr <= off < rawptr + rawsize:
            return 0x140000000 + sva + (off - rawptr)
    return None

def va2off(va):
    rva = va - 0x140000000
    for name, sva, vsize, rawptr, rawsize in sections:
        if sva <= rva < sva + max(vsize, rawsize):
            d = rva - sva
            if d < rawsize:
                return rawptr + d
    return None

# --- semua posisi awal nama 'frontend/dist/...' -> VA ---
starts = set()
for m in re.finditer(rb'frontend/dist/', data):
    va = off2va(m.start())
    if va:
        starts.add(va)
print(f'{len(starts)} kandidat awal nama', file=sys.stderr)

# --- cari pasangan (name.ptr, name.len) di seluruh image ---
NAME_RE = re.compile(rb'^frontend/dist/[!-~]+$')
entries = {}
for off in range(0, len(data) - 48, 8):
    ptr = struct.unpack_from('<Q', data, off)[0]
    if ptr not in starts:
        continue
    nlen = struct.unpack_from('<Q', data, off + 8)[0]
    if not (15 < nlen < 300):
        continue
    noff = va2off(ptr)
    if noff is None:
        continue
    name = data[noff:noff + nlen]
    if not NAME_RE.match(name):
        continue
    dptr, dlen = struct.unpack_from('<QQ', data, off + 16)
    if dlen == 0:
        entries[name.decode()] = b''   # direktori
        continue
    if not (0 < dlen < 30_000_000):
        continue
    doff = va2off(dptr)
    if doff is None:
        continue
    content = data[doff:doff + dlen]
    if len(content) != dlen:
        continue
    entries[name.decode()] = content

print(f'{len(entries)} entri embed.FS ({sum(1 for v in entries.values() if v == b"")} dir)', file=sys.stderr)

nfile = 0
for name, content in sorted(entries.items()):
    rel = name[len('frontend/dist/'):] if name.startswith('frontend/dist/') else name
    if rel.endswith('/') or content == b'':
        continue
    dst = os.path.join(OUT, rel)
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    open(dst, 'wb').write(content)
    nfile += 1
print(f'{nfile} file ditulis ke {OUT}', file=sys.stderr)
