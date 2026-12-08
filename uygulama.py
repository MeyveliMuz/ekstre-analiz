"""transactions.csv + mutabakat.csv -> output/harcama.html (tek dosyalik, cevrimdisi mini uygulama)"""
import calendar
import csv
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import analiz

BASE = Path(__file__).resolve().parent
OUT = BASE / 'output'
HARCAMA_TURLERI = ('harcama', 'taksit', 'iade', 'faiz_ucret', 'nakit_cekim')
# Uygulamada gosterilmeyen bankalar. VakifBank Bankomat bir banka karti (kredi karti degil);
# kullanicinin istegiyle ozetten cikarildi. Ekstreleri indirilmeye devam eder, istenirse buradan geri eklenir.
from ayarlar import HARIC_BANKALAR, EK_NOTLAR, son4
KART = {'ziraat': f'Bankkart …{son4("ziraat")}', 'isbank': f'Maximum …{son4("isbank")}', 'akbank': f'Axess …{son4("akbank")}', 'vakifbank': f'Bankomat …{son4("vakifbank")}', 'nakit': 'kart dışı ödemeler'}


def ay_listesi(ilk, son):
    y, a = int(ilk[:4]), int(ilk[5:7])
    out = []
    while f'{y:04d}-{a:02d}' <= son:
        out.append(f'{y:04d}-{a:02d}')
        y, a = (y + 1, 1) if a == 12 else (y, a + 1)
    return out


def main():
    bugun = date.today()
    rows = analiz.yukle()
    harc = [r for r in rows if r['donem_ici'] == 'evet' and r['islem_turu'] in HARCAMA_TURLERI
            and r['banka'] not in HARIC_BANKALAR]
    with open(OUT / 'mutabakat.csv', encoding='utf-8-sig') as f:
        mut = [m for m in csv.DictReader(f) if m['banka'] not in HARIC_BANKALAR]

    # Aylar ekstre donemine gore: ekstre, donem baslangicinin ayina yazilir (05.10-04.11 -> Ekim).
    aylar = ay_listesi(min(r['ekstre_ay'] for r in harc), max(r['ekstre_ay'] for r in harc))

    araliklar, donemler = {}, {ay: {} for ay in aylar}
    for m in mut:
        if m['kapsam_basi']:
            araliklar.setdefault(m['banka'], []).append((date.fromisoformat(m['kapsam_basi']), date.fromisoformat(m['kapsam_sonu'])))
            if m['kapsam_basi'][:7] in donemler:
                donemler[m['kapsam_basi'][:7]][m['banka']] = [m['kapsam_basi'], m['kapsam_sonu']]
    # Kapsam: o ayin ekstresi var mi (1) yok mu (0)
    kapsam = {ay: {b: (1 if b in donemler[ay] else 0) for b in araliklar} for ay in aylar}

    son_ekstre = {b: max(e for _, e in ar).isoformat() for b, ar in araliklar.items()}
    bekleyen = {}
    for b, son in son_ekstre.items():
        son_d = date.fromisoformat(son)
        sonraki = son_d + timedelta(days=31)
        if b == 'akbank':
            bekleyen[b] = ('Akbank mailinde PDF yok: ekstreyi Akbank Mobil/Juzdan\'dan PDF olarak indirip konusu '
                           '"Axess Hesap Özetiniz" olacak şekilde kendinize mail atın; rutin onu alır.')
        elif b == 'vakifbank':
            bekleyen[b] = ('Bankomat özeti yalnızca kartla alışveriş yapılan aylar için geliyor olabilir; '
                           'eksik aylar harcama olmadığı anlamına da gelebilir.')
        elif bugun >= sonraki:
            bekleyen[b] = (f'{sonraki.strftime("%d.%m.%Y")} civarı kesilen ekstrenin maili henüz gelmedi '
                           '(genelde kesimden 1–3 gün sonra gelir; bir sonraki rutin çalışmasında alınır).')
        else:
            bekleyen[b] = f'Sonraki ekstre {sonraki.strftime("%d.%m.%Y")} civarında bekleniyor.'

    if any(r['banka'] == 'nakit' for r in harc):
        bekleyen['nakit'] = 'Kartla ödenmeyen harcamalar (nakit, havale, ceza vb.) elle_harcamalar.csv dosyasına yazılır.'
    farkli = []
    for m in mut:
        if m['fark'] in ('', '0.00', '-0.00'):
            continue
        neden = {'akbank': 'Chip-para satırı'}.get(m['banka'], 'İncelenmeli')
        farkli.append({'banka': m['banka'], 'donem': m['donem'], 'fark': float(m['fark']), 'neden': neden})

    kalan = [x for x in analiz.kalan_taksitler(rows) if x['kalan_taksit'] > 0 and x['banka'] not in HARIC_BANKALAR]
    isl = [{
        'm': r['ekstre_ay'], 't': r['tarih'], 'b': r['banka'], 's': r['satici'], 'a': r['aciklama_ham'],
        'k': r['kategori'] or 'Diğer', 'g': 1 if r['kategori_guven'] == 'dusuk' else 0, 'v': round(r['tutar'], 2),
        'tur': r['islem_turu'], 'x': f"{r['taksit_no']}/{r['taksit_toplam']}" if r['taksit_no'] else '',
    } for r in sorted(harc, key=lambda r: r['tarih'])]

    veri = {
        'aylar': aylar, 'islemler': isl, 'kapsam': kapsam, 'donemler': donemler, 'bankalar': sorted(araliklar) + (['nakit'] if any(r['banka'] == 'nakit' for r in harc) else []),
        # VakifBank Bankomat ozeti yalnizca harcama olan aylarda geliyor gibi; eksik ayini uyari sayma
        'kapsam_beklenen': {b: b != 'vakifbank' for b in araliklar}, 'son_ekstre': son_ekstre, 'bekleyen': bekleyen,
        'kart': KART, 'mutabakat': {'toplam': len(mut), 'farkli': farkli},
        'kalan_taksit': [{k: x[k] for k in ('banka', 'satici', 'kalan_taksit', 'taksit_sayisi', 'taksit_tutari', 'kalan_tutar')}
                         for x in kalan],
        'guncelleme': datetime.now().strftime('%d.%m.%Y %H:%M'),
        'notlar': [
            'Aylar ekstre dönemine göredir: her ekstre, döneminin başladığı aya yazılır (örn. 05.10–04.11 dönemi = Ekim). Bu yüzden bir ayın sekmesinde ertesi ayın ilk günlerine ait işlemler de görünebilir.',
            'Harcama = alışverişler + ödenen taksitler + faiz/ücret − iadeler. Kart borcu ödemeleri, kartlar arası transferler ve puan/chip-para hareketleri dahil değil.',
            'Taksitler ödendiği ayın harcaması olarak sayılır; işlem listesinde "taksit 2/3" etiketiyle görünür.',
            '"tahmini" etiketli işlemlerin kategorisi kurala göre tahmin edildi. Düzeltmek için category_rules.csv dosyasını düzenleyin; bir sonraki çalışmada uygulanır.',
            'Banka hesap hareketleri (havale/EFT, otomatik ödemeler, ATM) ve ekstresi mail ile gelmeyen kartlar burada yok.',
            '"Nakit / elden" kartla ödenmeyen harcamalardır (nakit, havale vb.). elle_harcamalar.csv dosyasına satır ekleyerek girilir; ay sütunu hangi ekstre ayına yazılacağını belirler.',
        ] + (['VakıfBank Bankomat (banka kartı) özete dahil edilmedi; yalnızca kredi kartları gösteriliyor.']
             if 'vakifbank' in HARIC_BANKALAR else []) + EK_NOTLAR,
    }
    js = json.dumps(veri, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
    sablon = (BASE / 'uygulama_sablon.html').read_text(encoding='utf-8')
    (OUT / 'harcama.html').write_text(sablon.replace('/*VERI*/', js), encoding='utf-8')
    print('yazildi:', OUT / 'harcama.html', f'({len(isl)} islem, {len(aylar)} ay)')


if __name__ == '__main__':
    main()
