#!/usr/bin/env python3
"""Dump string lengkap pada VA tertentu. Pakai: dump_str.py 0xVA [0xVA...]"""
import struct, sys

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
    name = data[off:off + 8].rstrip(b'\0').decode()
    vsize, va, rawsize, rawptr = struct.unpack_from('<IIII', data, off + 8)
    sections.append((name, va, vsize, rawptr, rawsize))


def va2off(va):
    rva = va - 0x140000000
    for name, sva, vsize, rawptr, rawsize in sections:
        if sva <= rva < sva + max(vsize, rawsize) and rva - sva < rawsize:
            return rawptr + (rva - sva)
    return None


def off2va(off):
    for name, sva, vsize, rawptr, rawsize in sections:
        if rawptr <= off < rawptr + rawsize:
            return 0x140000000 + sva + (off - rawptr)
    return None


for arg in sys.argv[1:]:
    va = int(arg, 16)
    off = va2off(va)
    if off is None:
        print(f'{arg}: di luar section')
        continue
    # panjang = sampai NUL, atau jika tidak ada NUL dalam 8KB, cari akhir wajar
    end = data.find(b'\0', off, off + 20000)
    ln = (end - off) if end != -1 else 6000
    s = data[off:off + ln]
    # perbaiki: string Go tanpa NUL -> potong di batas non-printable beruntun
    try:
        txt = s.decode('utf-8')
    except UnicodeDecodeError:
        txt = s.decode('latin1')
    print(f'===== {arg} (len~{ln}) =====')
    print(txt)
    print()
