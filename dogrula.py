"""Rapor oncesi dogrulamalar -> output/dogrulama.json"""
import csv
import json
import random
import re
from pathlib import Path

import pdfplumber

import akbank_metin
from ayristir import sayfalar

BASE = Path(__file__).resolve().parent


def tr_bicim(v):
    s = f'{abs(v):,.2f}'
    return s.replace(',', 'X').replace('.', ',').replace('X', '.')


def en_bicim(v):
    return f'{abs(v):,.2f}'


def sayfa_metni(yol, sno, banka):
    with pdfplumber.open(BASE / yol) as p:
        t = p.pages[int(sno) - 1].extract_text() or ''
    return '\n'.join(akbank_metin.satirlar_coz(t)) if banka == 'akbank' else t


def ornek_kontrol(rows):
    rnd = random.Random(20261104)
    sonuc = []
    for banka in ('ziraat', 'isbank', 'akbank', 'vakifbank'):
        aday = [r for r in rows if r['banka'] == banka and r['islem_turu'] in ('harcama', 'taksit', 'iade', 'faiz_ucret')
                and r['donem_ici'] == 'evet']
        for r in rnd.sample(aday, min(5, len(aday))):
            metin = sayfa_metni(r['kaynak_dosya'], r['kaynak_sayfa'], banka)
            t = r['tarih']
            m = re.search(r'ilk_islem=([\d-]+)', r['not'])
            if m:
                t = m.group(1)
            y, a, g = t.split('-')
            v = float(r['tutar_tl'])
            # Bicimler bankaya ve PDF turune gore degisir (isCep ekstresi: 4.10.2026 + 1,832.75)
            tarihler = (f'{g}/{a}/{y}', f'{g}.{a}.{y}', f'{int(g)}.{a}.{y}')
            tutarlar = (tr_bicim(v), en_bicim(v))
            satirlar = [ln for ln in metin.splitlines() if ln.startswith(tarihler) and any(x in ln for x in tutarlar)]
            sonuc.append({'banka': banka, 'tarih': r['tarih'], 'satici': r['satici'], 'tutar': float(r['tutar_tl']),
                          'kaynak': f"{r['kaynak_dosya']}#s{r['kaynak_sayfa']}",
                          'sonuc': 'eslesti' if satirlar else 'BULUNAMADI'})
    return sonuc


def tc_gecerli(s):
    d = [int(c) for c in s]
    if d[0] == 0:
        return False
    if ((sum(d[0:9:2]) * 7 - sum(d[1:8:2])) % 10) != d[9]:
        return False
    return sum(d[:10]) % 10 == d[10]


def kisisel_veri_tarama():
    bulgular = []
    for f in list((BASE / 'output').glob('*.csv')) + list((BASE / 'output').glob('*.json')) + \
            list((BASE / 'output').glob('*.html')):
        if f.name == 'dogrulama.json':
            continue
        metin = f.read_text(encoding='utf-8-sig', errors='ignore')
        for m in re.finditer(r'(?<!\d)\d{4}[ -]?\d{4}[ -]?\d{4}[ -]?\d{4}(?!\d)', metin):
            bulgular.append({'dosya': f.name, 'tur': 'kart_no_olasi', 'deger': m.group()[:4] + '…'})
        for m in re.finditer(r'(?<!\d)\d{4}[ -]?\d{2}\*\*', metin):
            bulgular.append({'dosya': f.name, 'tur': 'maskeli_kart_basi', 'deger': m.group()[:4] + '…'})
        for m in re.finditer(r'(?<!\d)[1-9]\d{10}(?!\d)', metin):
            if tc_gecerli(m.group()):
                bulgular.append({'dosya': f.name, 'tur': 'tc_kimlik_olasi', 'deger': m.group()[:2] + '…'})
        for m in re.finditer(r'\bTR\d{2}[ \d*]{10,}', metin):
            bulgular.append({'dosya': f.name, 'tur': 'iban_olasi', 'deger': 'TR…'})
    return bulgular


def main():
    with open(BASE / 'output' / 'transactions.csv', encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))
    analiz = json.loads((BASE / 'output' / 'analiz.json').read_text(encoding='utf-8'))
    kat_top = round(sum(k['tutar'] for k in analiz['kategoriler']), 2)
    kat_ay_top = round(sum(sum(v.values()) for v in analiz['kat_ay'].values()), 2)
    with open(BASE / 'output' / 'mutabakat.csv', encoding='utf-8-sig') as f:
        mut = list(csv.DictReader(f))
    out = {
        'kategori_toplami': kat_top, 'genel_toplam': analiz['toplam'],
        'kategori_eslesiyor': abs(kat_top - analiz['toplam']) < 0.01 and abs(kat_ay_top - analiz['toplam']) < 0.01,
        'aylik_eslesiyor': abs(sum(analiz['aylik'].values()) - analiz['toplam']) < 0.01,
        'ornekler': ornek_kontrol(rows),
        'kisisel_veri': kisisel_veri_tarama(),
        'mutabakat_farkli': [m for m in mut if m['fark'] not in ('', '0.00', '-0.00')],
        'mutabakat_sayisi': len(mut),
    }
    (BASE / 'output' / 'dogrulama.json').write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')
    print('kategori toplami', kat_top, 'genel', analiz['toplam'], 'eslesiyor:', out['kategori_eslesiyor'],
          '| aylik eslesiyor:', out['aylik_eslesiyor'])
    for o in out['ornekler']:
        print(f"  {o['sonuc']:10} {o['banka']:9} {o['tarih']} {o['tutar']:>9} {o['satici'][:30]}")
    print('kisisel veri bulgusu:', out['kisisel_veri'] or 'yok')
    print('mutabakat farkli:', [(m['banka'], m['donem'], m['fark']) for m in out['mutabakat_farkli']])


if __name__ == '__main__':
    main()
