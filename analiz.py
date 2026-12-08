"""transactions.csv -> output/analiz.json (rapor.py bunu kullanir)."""
import csv
import json
import re
from ayarlar import son4
import statistics
from collections import defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parent
DONEM = ('2026-05-04', '2026-11-04')
AY_SAYISI = 6.0
HARCAMA_TURLERI = ('harcama', 'taksit', 'iade', 'faiz_ucret', 'nakit_cekim')
KART_ADI = {'ziraat': f'Ziraat Bankkart …{son4("ziraat")}', 'isbank': f'İş Bankası Maximum …{son4("isbank")}',
            'akbank': f'Akbank Axess …{son4("akbank")}', 'vakifbank': f'VakıfBank Bankomat …{son4("vakifbank")}'}
AY_ADI = {'05': 'Mayıs', '06': 'Haziran', '07': 'Temmuz', '08': 'Ağustos', '09': 'Eylül',
          '10': 'Ekim', '11': 'Kasım'}


def r2(x):
    return round(x + 0.0, 2)


def yukle():
    with open(BASE / 'output' / 'transactions.csv', encoding='utf-8-sig') as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r['tutar'] = float(r['tutar_tl'])
        r['ay'] = r.get('ekstre_ay') or r['tarih'][:7]
    return rows


def kalan_taksitler(rows):
    """Her taksit plani icin gorulen en yuksek taksit no'dan kalanlari cikarir."""
    planlar = defaultdict(list)
    for r in rows:
        if r['islem_turu'] != 'taksit':
            continue
        anahtar_satici = re.sub(r'[^A-Z]', '', r['satici'].upper())[:10]
        planlar[(r['banka'], anahtar_satici, r['taksit_toplam_tutar'], r['taksit_toplam'])].append(r)
    sonuc = []
    for (banka, _, toplam_tutar, top), lst in planlar.items():
        lst.sort(key=lambda x: int(x['taksit_no']))
        son = lst[-1]
        en_yuksek = int(son['taksit_no'])
        # Ziraat: Bankkart Lira ile odenen taksit (TL 0) ayni saticida, son taksitten sonra
        puanla = [r for r in rows if r['banka'] == banka and r['islem_turu'] == 'diger'
                  and 'Bankkart Lira' in r['aciklama_ham'] and r['tarih'] > son['tarih']
                  and son['satici'].split()[0].upper()[:6] in r['aciklama_ham'].upper()]
        en_yuksek += len(puanla)
        kalan = int(top) - en_yuksek
        sonuc.append({
            'banka': banka, 'kart': KART_ADI[banka], 'satici': son['satici'],
            'ilk_islem': (re.search(r'ilk_islem=([\d-]+)', son['not']) or [None, ''])[1] or lst[0]['tarih'],
            'toplam_tutar': float(toplam_tutar), 'taksit_sayisi': int(top), 'odenen': en_yuksek,
            'kalan_taksit': max(kalan, 0), 'taksit_tutari': son['tutar'],
            'kalan_tutar': r2(max(kalan, 0) * son['tutar']),
            'puanla_odenen': len(puanla), 'vade_farki': 'vade_farki_dahil' in son['not'],
        })
    return sorted(sonuc, key=lambda x: (-x['kalan_tutar'], x['satici']))


def main():
    rows = yukle()
    don = [r for r in rows if r['donem_ici'] == 'evet']
    harc = [r for r in don if r['islem_turu'] in HARCAMA_TURLERI]
    toplam = r2(sum(r['tutar'] for r in harc))

    aylar = sorted({r['ay'] for r in harc})
    aylik = {a: r2(sum(r['tutar'] for r in harc if r['ay'] == a)) for a in aylar}
    aylik_banka = {a: {b: r2(sum(r['tutar'] for r in harc if r['ay'] == a and r['banka'] == b))
                       for b in KART_ADI} for a in aylar}

    kat = defaultdict(float)
    kat_tahmini = defaultdict(float)
    for r in harc:
        kat[r['kategori']] += r['tutar']
        if r['kategori_guven'] == 'dusuk':
            kat_tahmini[r['kategori']] += r['tutar']
    kategoriler = sorted(({'kategori': k, 'tutar': r2(v), 'tahmini': r2(kat_tahmini[k]),
                           'pay': r2(100 * v / toplam)} for k, v in kat.items()), key=lambda x: -x['tutar'])
    kat_ay = {k['kategori']: {a: r2(sum(r['tutar'] for r in harc if r['kategori'] == k['kategori'] and r['ay'] == a))
                              for a in aylar} for k in kategoriler}

    sat = defaultdict(lambda: {'tutar': 0.0, 'adet': 0, 'kategori': '', 'bankalar': set()})
    for r in harc:
        if r['islem_turu'] == 'faiz_ucret':
            continue
        s = sat[r['satici']]
        s['tutar'] += r['tutar']
        s['adet'] += 1 if r['islem_turu'] != 'iade' else 0
        s['kategori'] = r['kategori']
        s['bankalar'].add(r['banka'])
    saticilar = sorted(({'satici': k, 'tutar': r2(v['tutar']), 'adet': v['adet'], 'kategori': v['kategori'],
                         'kartlar': sorted(v['bankalar'])} for k, v in sat.items()), key=lambda x: -x['tutar'])

    tekil = sorted((r for r in harc if r['islem_turu'] in ('harcama', 'nakit_cekim')), key=lambda r: -r['tutar'])[:15]
    tekil = [{'tarih': r['tarih'], 'satici': r['satici'], 'aciklama': r['aciklama_ham'], 'tutar': r['tutar'],
              'kategori': r['kategori'], 'kart': KART_ADI.get(r['banka'], 'Nakit / elden'), 'tahmini': r['kategori_guven'] == 'dusuk'}
             for r in tekil]

    # Duzenli odemeler: >=3 farkli ayda gorulen ve (abonelik/fatura ya da tutari istikrarli) saticilar
    duzenli = []
    gruplar = defaultdict(list)
    for r in harc:
        if r['islem_turu'] == 'harcama':  # taksitler ayri bolumde
            gruplar[r['satici']].append(r)
    for s, lst in gruplar.items():
        aylar_s = sorted({r['ay'] for r in lst})
        kat_s = lst[0]['kategori']
        abonelik = kat_s in ('Abonelikler', 'Faturalar')
        if len(aylar_s) < (2 if abonelik else 3) or '(çeşitli)' in s:
            continue
        tut = [r['tutar'] for r in lst]
        ort = statistics.mean(tut)
        cv = statistics.pstdev(tut) / ort if ort else 9
        if abonelik or cv < 0.15:
            duzenli.append({'satici': s, 'kategori': kat_s, 'ortalama': r2(ort), 'adet': len(lst),
                            'ay_sayisi': len(aylar_s), 'siklik': 'aylık' if len(lst) <= len(aylar_s) + 1 else f'{len(lst)} kez / {len(aylar_s)} ay',
                            'son_odeme': max(r['tarih'] for r in lst), 'toplam': r2(sum(tut)),
                            'taksit': lst[0]['islem_turu'] == 'taksit'})
    duzenli.sort(key=lambda x: -x['toplam'])

    kartlar = []
    for b, ad in KART_ADI.items():
        lst = [r for r in harc if r['banka'] == b]
        kartlar.append({'banka': b, 'kart': ad, 'tutar': r2(sum(r['tutar'] for r in lst)), 'adet': len(lst),
                        'pay': r2(100 * sum(r['tutar'] for r in lst) / toplam) if toplam else 0})

    taksit_odenen = r2(sum(r['tutar'] for r in harc if r['islem_turu'] == 'taksit'))
    taksitli_alisveris = sorted({(r['banka'], r['satici'], r['taksit_toplam_tutar'], r['taksit_toplam'])
                                 for r in harc if r['islem_turu'] == 'taksit'})
    vade_farki = []
    for b, s, tt, top in taksitli_alisveris:
        plan = [r for r in rows if r['banka'] == b and r['satici'] == s and r['taksit_toplam_tutar'] == tt
                and 'vade_farki_dahil' in r['not']]
        if plan and len({r['taksit_no'] for r in plan}) == int(top):
            vade_farki.append({'satici': s, 'kart': KART_ADI[b], 'pesin': float(tt),
                               'odenen': r2(sum(r['tutar'] for r in plan)),
                               'fark': r2(sum(r['tutar'] for r in plan) - float(tt))})

    faiz = [r for r in harc if r['islem_turu'] == 'faiz_ucret']
    faiz_detay = defaultdict(float)
    for r in faiz:
        faiz_detay[(KART_ADI.get(r['banka'], 'Nakit / elden'), re.sub(r'\s*\(.*\)', '', r['aciklama_ham']).strip())] += r['tutar']
    iade_toplam = r2(sum(r['tutar'] for r in harc if r['islem_turu'] == 'iade'))
    kart_odemeleri = r2(-sum(r['tutar'] for r in don if r['islem_turu'] == 'kart_odemesi'))
    disari = [r for r in rows if r['donem_ici'] == 'hayir' and r['islem_turu'] in HARCAMA_TURLERI]

    out = {
        'donem': DONEM, 'toplam': toplam, 'aylik_ortalama': r2(toplam / AY_SAYISI), 'islem_sayisi': len(harc),
        'aylik': aylik, 'aylik_banka': aylik_banka, 'kategoriler': kategoriler, 'kat_ay': kat_ay,
        'saticilar': saticilar[:15], 'satici_sayisi': len(saticilar), 'tekil': tekil, 'duzenli': duzenli,
        'kartlar': kartlar, 'taksit_odenen': taksit_odenen, 'kalan_taksitler': kalan_taksitler(rows),
        'vade_farki': vade_farki,
        'faiz_toplam': r2(sum(r['tutar'] for r in faiz)),
        'faiz_detay': sorted(({'kart': k[0], 'kalem': k[1], 'tutar': r2(v)} for k, v in faiz_detay.items()),
                             key=lambda x: -x['tutar']),
        'nakit_toplam': r2(sum(r['tutar'] for r in harc if r['islem_turu'] == 'nakit_cekim')),
        'iade_toplam': iade_toplam, 'kart_odemeleri': kart_odemeleri,
        'donem_disi_kirpilan': {'adet': len(disari), 'tutar': r2(sum(r['tutar'] for r in disari))},
        'tahmini_kategori_tutar': r2(sum(r['tutar'] for r in harc if r['kategori_guven'] == 'dusuk')),
        'isaretli': [{'tarih': r['tarih'], 'satici': r['satici'], 'tutar': r['tutar'], 'not': r['not']}
                     for r in harc if 'kontrol_et' in r['not']],
        'ay_adi': AY_ADI,
    }
    (BASE / 'output' / 'analiz.json').write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding='utf-8')

    print('TOPLAM', toplam, 'aylik ort', out['aylik_ortalama'], 'islem', len(harc))
    print('AYLIK', aylik)
    for a in aylar:
        print('  ', a, aylik_banka[a])
    print('KATEGORI'); [print('  ', k) for k in kategoriler]
    print('SATICI'); [print('  ', s) for s in saticilar[:15]]
    print('TEKIL'); [print('  ', t['tarih'], t['satici'], t['tutar'], t['kategori']) for t in tekil]
    print('DUZENLI'); [print('  ', d) for d in duzenli]
    print('KARTLAR', kartlar)
    print('TAKSIT odenen', taksit_odenen); [print('  ', k) for k in out['kalan_taksitler']]
    print('VADE', vade_farki)
    print('FAIZ', out['faiz_toplam'], out['faiz_detay'])
    print('NAKIT', out['nakit_toplam'], 'IADE', iade_toplam, 'KART ODEME', kart_odemeleri, 'DISARI', out['donem_disi_kirpilan'])
    print('TAHMINI', out['tahmini_kategori_tutar'], 'ISARETLI', out['isaretli'])


if __name__ == '__main__':
    main()
