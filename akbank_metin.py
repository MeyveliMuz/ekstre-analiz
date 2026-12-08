"""Akbank PDF'lerindeki EBCDIC (cp1026) kodlu metni cozer.

pdfminer, bu yazitipindeki kodlari Adobe StandardEncoding glif adlariyla Unicode'a cevirir;
burada once ham bayt koduna geri donulur, sonra cp1026 ile cozulur.
"""
import re

import pdfplumber
from pdfminer.glyphlist import glyphname2unicode
from pdfminer.latin_enc import ENCODING

UNI2STD = {}
for ad, std, _mac, _win, _pdf in ENCODING:
    if std is None:
        continue
    u = glyphname2unicode.get(ad)
    if u:
        UNI2STD.setdefault(u, std)
CID = re.compile(r'\(cid:(\d+)\)')


def bayt(metin):
    out = bytearray()
    i = 0
    while i < len(metin):
        m = CID.match(metin, i)
        if m:
            out.append(int(m.group(1)) & 0xFF)
            i = m.end()
            continue
        c = metin[i]
        if c == '\n':
            out.append(0x25)  # EBCDIC LF
        elif c == ' ':
            out.append(0x40)  # pdfplumber'in sozcuk arasina ekledigi bosluk -> EBCDIC bosluk
        elif c in UNI2STD:
            out.append(UNI2STD[c])
        elif ord(c) < 256:
            out.append(ord(c))
        else:
            out.append(0x6F)  # '?'
        i += 1
    return bytes(out)


def coz(metin):
    return bayt(metin).decode('cp1026', errors='replace').replace('\x85', '\n').replace('\n', '\n')


def satirlar_coz(metin):
    """Her satiri ayri cozer (satir sonlari pdfplumber'dan gelir)."""
    return [bayt(s).decode('cp1026', errors='replace') for s in metin.split('\n')]


if __name__ == '__main__':
    import sys
    with pdfplumber.open(sys.argv[1]) as p:
        for i, pg in enumerate(p.pages, 1):
            print(f'--- sayfa {i}')
            print('\n'.join(satirlar_coz(pg.extract_text() or '')))
