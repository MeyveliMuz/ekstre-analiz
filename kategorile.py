"""islemler_ham.csv + category_rules.csv -> output/transactions.csv

Ayrica onay icin en yuksek tutarli 20 dusuk guvenli islemi output/onay_bekleyen.csv'ye yazar.
"""
import csv
import re
from ayarlar import kural_dosyasi
from pathlib import Path

BASE = Path(__file__).resolve().parent
DONEM = ('2026-05-01', '2099-12-31')  # takip baslangici; ust sinir yok (aylik rutin yeni aylari ekler)
TR = str.maketrans('İıIiŞşĞğÜüÖöÇç', 'IIIISSGGUUOOCC')
ALANLAR = ['tarih', 'banka', 'kart_son4', 'aciklama_ham', 'satici', 'tutar_tl', 'orijinal_tutar',
           'para_birimi', 'islem_turu', 'taksit_no', 'taksit_toplam', 'kategori', 'kategori_guven',
           'kaynak_dosya', 'kaynak_sayfa', 'taksit_toplam_tutar', 'ekstre_ay', 'donem_ici', 'not']


def norm(s):
    return s.translate(TR).upper()


def kurallar():
    out = []
    with open(kural_dosyasi(), encoding='utf-8-sig') as f:
        for r in csv.DictReader(f):
            if not r['desen'] or r['desen'].startswith('#'):
                continue
            out.append((re.compile(r['desen']), r['satici'], r['kategori'], r['guven'] or 'yuksek'))
    return out


def temiz_aciklama(a):
    a = re.sub(r'^\d\d/\d\d ', '', a)            # taksit satirindaki ilk islem tarihi
    a = re.sub(r' \d\d\.Tak\b', '', a)
    return a


def main():
    kr = kurallar()
    with open(BASE / 'output' / 'islemler_ham.csv', encoding='utf-8-sig') as f:
        satirlar = list(csv.DictReader(f))
    # Ekstre ayi: islemin geldigi ekstrenin donem baslangicinin ayi (or. 05.10-04.11 donemi -> Ekim).
    with open(BASE / 'output' / 'mutabakat.csv', encoding='utf-8-sig') as f:
        ekstre_ay = {m['kaynak_dosya']: m['kapsam_basi'][:7] for m in csv.DictReader(f) if m['kapsam_basi']}
    for s in satirlar:
        s['not'] = s.pop('not_', '')
        s['ekstre_ay'] = ekstre_ay.get(s['kaynak_dosya'], s['tarih'][:7])
        s['donem_ici'] = 'evet' if DONEM[0][:7] <= s['ekstre_ay'] <= DONEM[1][:7] else 'hayir'
        tur = s['islem_turu']
        a = norm(temiz_aciklama(s['aciklama_ham']))
        if tur == 'faiz_ucret':
            s.update(satici=s['aciklama_ham'], kategori='Faiz ve ücretler', kategori_guven='yuksek')
            continue
        if tur == 'nakit_cekim' or re.search(r'NAKIT AVANS|TAKSITLI AVANS', a):
            s.update(satici='Nakit çekim', kategori='Nakit çekim', kategori_guven='yuksek')
            continue
        if tur in ('kart_odemesi', 'transfer', 'diger'):
            s.update(satici=s['aciklama_ham'], kategori='', kategori_guven='')
            continue
        for desen, satici, kat, guven in kr:
            if desen.search(a):
                s.update(satici=satici, kategori=kat, kategori_guven=guven)
                break
        else:
            s.update(satici=temiz_aciklama(s['aciklama_ham']), kategori='Diğer', kategori_guven='dusuk')

    # Iadeyi eslesen alisverisle birlikte degerlendir: alisveris donem disindaysa iade de donem disi sayilir.
    for s in satirlar:
        if s['islem_turu'] != 'iade':
            continue
        tutar = -float(s['tutar_tl'])
        a = norm(s['aciklama_ham'])[:12]
        eslesen = [h for h in satirlar if h['islem_turu'] == 'harcama' and h['banka'] == s['banka']
                   and abs(float(h['tutar_tl']) - tutar) < 0.01 and h['tarih'] <= s['tarih']
                   and norm(h['aciklama_ham'])[:12] == a]
        if eslesen:
            h = max(eslesen, key=lambda x: x['tarih'])
            if h['donem_ici'] != s['donem_ici']:
                s['donem_ici'] = h['donem_ici']
                s['not'] = (s['not'] + f";iade_eslesen_alisveris={h['tarih']}").strip(';')

    # Kartla odenmeyen harcamalar (nakit, havale, e-Devlet vb.): elle_harcamalar.csv
    # Sutunlar: ay (ekstre ayi, YYYY-MM), tarih (istege bagli, YYYY-MM-DD), aciklama, tutar, kategori
    elle = BASE / 'elle_harcamalar.csv'
    if elle.exists():
        with open(elle, encoding='utf-8-sig') as f:
            for e in csv.DictReader(f):
                if not (e.get('ay') or '').strip() or not (e.get('tutar') or '').strip():
                    continue
                ay = e['ay'].strip()
                tarih_ = (e.get('tarih') or '').strip()
                satirlar.append({
                    'tarih': tarih_ or ay + '-01', 'banka': 'nakit', 'kart_son4': '',
                    'aciklama_ham': e['aciklama'].strip(), 'satici': e['aciklama'].strip(),
                    'tutar_tl': str(float(e['tutar'].replace(',', '.'))), 'orijinal_tutar': '', 'para_birimi': 'TRY',
                    'islem_turu': 'harcama', 'taksit_no': '', 'taksit_toplam': '',
                    'kategori': (e.get('kategori') or '').strip() or 'Diğer', 'kategori_guven': 'yuksek',
                    'kaynak_dosya': 'elle_harcamalar.csv', 'kaynak_sayfa': '', 'taksit_toplam_tutar': '',
                    'ekstre_ay': ay, 'donem_ici': 'evet' if DONEM[0][:7] <= ay <= DONEM[1][:7] else 'hayir',
                    'not': 'elle_girildi' + ('' if tarih_ else ';tarih_yok'),
                })

    with open(BASE / 'output' / 'transactions.csv', 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=ALANLAR, extrasaction='ignore')
        w.writeheader()
        w.writerows(sorted(satirlar, key=lambda r: (r['tarih'], r['banka'])))

    dusuk = [s for s in satirlar if s['kategori_guven'] == 'dusuk' and s['donem_ici'] == 'evet']
    dusuk.sort(key=lambda s: -abs(float(s['tutar_tl'])))
    with open(BASE / 'output' / 'onay_bekleyen.csv', 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=['tarih', 'banka', 'aciklama_ham', 'tutar_tl', 'satici', 'kategori'],
                           extrasaction='ignore')
        w.writeheader()
        w.writerows(dusuk[:20])
    print('toplam satir:', len(satirlar), '| donem ici dusuk guvenli (tahmini kategori):', len(dusuk))


if __name__ == '__main__':
    main()
