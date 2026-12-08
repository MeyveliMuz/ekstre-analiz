"""Ekstre PDF'lerinden islemleri cikarir.

Cikti: output/islemler_ham.csv (kategorisiz) ve output/mutabakat.csv
Kategori atamasi ve rapor kategorile.py / rapor.py tarafindan yapilir.
"""
import csv
import re
from ayarlar import son4
from pathlib import Path

import pdfplumber

BASE = Path(__file__).resolve().parent
TUTAR = r'-?\d{1,3}(?:\.\d{3})*,\d{2}'


def sayi(s):
    """Turkce sayi bicimi: 11.121,92 -> 11121.92"""
    s = s.strip().replace('+', '')
    return round(float(s.replace('.', '').replace(',', '.')), 2)


def tarih(s):
    g, a, y = re.split(r'[/.]', s)
    return f'{y}-{a}-{g}'


def sayfalar(yol):
    """Ayni metne sahip tekrar eden sayfalari atlar (Ziraat 2. sayfa kopyasi)."""
    seen, out = set(), []
    with pdfplumber.open(yol) as p:
        for i, pg in enumerate(p.pages, 1):
            t = pg.extract_text() or ''
            if not t.strip():
                out.append((i, None))  # metin yok -> OCR gerekir
                continue
            if t in seen:
                continue
            seen.add(t)
            out.append((i, t))
    return out


def kaynak_klasorleri():
    """raw/ ve manual/ altindaki (banka, pdf) ciftleri."""
    for kok in ('raw', 'manual'):
        for f in sorted((BASE / kok).glob('*/*.pdf')):
            d = BASE / 'decrypted' / f.parent.name / f.name
            yield f.parent.name, (d if d.exists() else f)


def satir(**k):
    base = dict(tarih='', banka='', kart_son4='', aciklama_ham='', satici='', tutar_tl=0.0,
                orijinal_tutar='', para_birimi='TRY', islem_turu='harcama', taksit_no='',
                taksit_toplam='', kategori='', kategori_guven='', kaynak_dosya='', kaynak_sayfa='',
                taksit_toplam_tutar='', not_='')
    base.update(k)
    return base


# ---------------------------------------------------------------- Ziraat
Z_ISLEM = re.compile(rf'^(\d\d/\d\d/\d{{4}}) (.*?) ({TUTAR})(\+?)(?: ({TUTAR}))?$')
Z_TAKSIT = re.compile(rf'^(\d\d/\d\d/\d{{4}}) (.*?) ({TUTAR}) TL İşlemin (\d+)/(\d+) Taksidi ({TUTAR})(?: {TUTAR})?$')
Z_OZET = re.compile(rf'({TUTAR}) TL \+ ({TUTAR}) TL \+ ({TUTAR}) TL - ({TUTAR}) TL = ({TUTAR}) TL')
Z_FAIZ = re.compile(r'(?i)^(?!.*(?:vapur|otopark|köprü|kopru|geçiş|gecis))(BSMV|KKDF|.*faiz.*|.*ücret.*|.*ucret.*|gecikme.*)$')


def ziraat(yol, kaynak):
    islemler, ozet = [], {}
    kart = re.search(r'_(\w+?)_', yol.name).group(1)
    for sno, t in sayfalar(yol):
        if t is None:
            continue
        m = re.search(r'Hesap Kesim Tarihi : (\d\d/\d\d/\d{4})', t)
        if m:
            ozet['donem_sonu'] = tarih(m.group(1))
        m = Z_OZET.search(t)
        if m:
            a, b, c, d, e = (sayi(x) for x in m.groups())
            ozet.update(devreden=a, harcama=b, faiz=c, odeme=d, borc=e)
        for ln in t.splitlines():
            mt = Z_TAKSIT.match(ln)
            if mt:
                dt, acik, toplam, no, top, tut = mt.groups()
                islemler.append(satir(tarih=tarih(dt), aciklama_ham=acik, tutar_tl=sayi(tut),
                                      islem_turu='taksit', taksit_no=no, taksit_toplam=top,
                                      taksit_toplam_tutar=sayi(toplam), kaynak_sayfa=sno))
                continue
            m = Z_ISLEM.match(ln)
            if not m:
                continue
            dt, acik, tut, arti, ek = m.groups()
            v = sayi(tut)
            tur = 'harcama'
            if arti:
                v = -v
                tur = 'kart_odemesi' if re.search(r'(?i)ödeme|odeme', acik) else 'iade'
            elif Z_FAIZ.match(acik.strip()):
                tur = 'faiz_ucret'
            elif acik.startswith('Bankkart Lira İle Ödeme'):
                tur = 'diger'
            elif re.search(r'(?i)nakit avans|nakit çekim', acik):
                tur = 'nakit_cekim'
            islemler.append(satir(tarih=tarih(dt), aciklama_ham=acik, tutar_tl=v, islem_turu=tur,
                                  kaynak_sayfa=sno,
                                  not_='bankkart_lira_ile_odendi' if tur == 'diger' else ''))
    for i in islemler:
        i.update(banka='ziraat', kart_son4=kart, kaynak_dosya=kaynak)
    if 'borc' in ozet:
        ozet['ekstre_net'] = round(ozet['borc'] - ozet['devreden'], 2)
        ozet['ekstre_harcama'] = round(ozet['harcama'] + ozet['faiz'], 2)
    return islemler, ozet


# ---------------------------------------------------------------- Is Bankasi
I_ISLEM = re.compile(rf'^(\d\d/\d\d/\d{{4}})(\S.*?) ({TUTAR})(?: (\d+)/(\d+) taksidi \(({TUTAR})\))?(?: ({TUTAR}))?$')
I_DOVIZ = re.compile(rf'^(.*?) (\d+(?:[.,]\d+)?) (USD|EUR|GBP) SATIŞ$')


IC_ISLEM = re.compile(r'^(\d{1,2}\.\d\d\.\d{4}) (.*?) (\d{1,3}(?:,\d{3})*\.\d{2})([+-])$')


def isbank_iscep(yol, kaynak):
    """isCep'ten indirilen ekstre: tarih 4.10.2026, tutar Ingilizce bicim + sondaki isaret (- borc, + alacak)."""
    islemler, ozet = [], {}
    for sno, t in sayfalar(yol):
        if t is None:
            continue
        m = re.search(r'Hesap Kesim Tarihi: (\d\d)/(\d\d)/(\d{4})', t)
        if m:
            ozet['donem_sonu'] = f'{m.group(3)}-{m.group(2)}-{m.group(1)}'
        m = re.search(r'Devir Bakiyesi: (-?)([\d,]+\.\d\d)', t)
        if m:
            v = float(m.group(2).replace(',', ''))
            ozet['devreden'] = v if m.group(1) == '-' else -v  # '-' = borc
        m = re.search(r'Hesap Özeti Borcu: ([\d,]+\.\d\d)', t)
        if m:
            ozet['borc'] = float(m.group(1).replace(',', ''))
        for ln in t.splitlines():
            m = IC_ISLEM.match(ln)
            if not m:
                continue
            dt, acik, tut, isaret = m.groups()
            acik = re.sub(r'\s*KAZANILAN MAX[İI]PUAN:[\d,.]+', '', acik).strip()
            g, a, y = dt.split('.')
            v = float(tut.replace(',', ''))
            v = v if isaret == '-' else -v
            if v < 0 and re.search(r'HESAPTAN AKTARIM|ÖDEME', acik):
                tur = 'kart_odemesi'
            elif v < 0:
                tur = 'iade'
            elif re.search(r'(?i)faiz|bsmv|kkdf|ücret|aidat', acik):
                tur = 'faiz_ucret'
            elif re.search(r'(?i)nakit', acik):
                tur = 'nakit_cekim'
            else:
                tur = 'harcama'
            islemler.append(satir(tarih=f'{y}-{a}-{int(g):02d}', aciklama_ham=acik, tutar_tl=round(v, 2),
                                  islem_turu=tur, kaynak_sayfa=sno))
    for i in islemler:
        i.update(banka='isbank', kart_son4=son4('isbank'), kaynak_dosya=kaynak)
    if 'borc' in ozet and 'devreden' in ozet:
        ozet['ekstre_net'] = round(ozet['borc'] - ozet['devreden'], 2)
    return islemler, ozet


def isbank(yol, kaynak):
    with pdfplumber.open(yol) as p:
        ilk = p.pages[0].extract_text() or ''
    if 'Devir Bakiyesi:' in ilk:
        return isbank_iscep(yol, kaynak)
    islemler, ozet = [], {}
    for sno, t in sayfalar(yol):
        if t is None:
            continue
        m = re.search(r'Hesap Kesim Tarihi: (\d\d\.\d\d\.\d{4})', t)
        if m:
            ozet['donem_sonu'] = tarih(m.group(1))
        m = re.search(rf'BİR ÖNCEKİ HESAP ÖZETİ BAKİYENİZ \*\*\* (\+?)({TUTAR})', t)
        if m:
            v = sayi(m.group(2))
            ozet['devreden'] = -v if m.group(1) == '+' else v  # '+' = alacak bakiyesi
        m = re.search(rf'^TOPLAM (\+?)({TUTAR}) TL', t, re.M)
        if m:
            v = sayi(m.group(2))
            ozet['borc'] = -v if m.group(1) == '+' else v  # '+' = alacak bakiyesi
        for ln in t.splitlines():
            m = I_ISLEM.match(ln)
            if not m:
                continue
            dt, acik, tut, tno, ttop, ttut, _puan = m.groups()
            v = sayi(tut)
            orj, pb = '', 'TRY'
            md = I_DOVIZ.match(acik)
            if md:
                acik, orj, pb = md.group(1), md.group(2).replace(',', '.'), md.group(3)
            if re.search(r'(?i)MAX[Iİ]PUAN|MGENC DIJITAL PLAT GAMING', acik):
                # Yalnizca MaxiPuan hareketi (yukleme/ilave/kampanya puani): TL bakiyeyi etkilemez
                islemler.append(satir(tarih=tarih(dt), aciklama_ham=acik.strip(), tutar_tl=0.0,
                                      orijinal_tutar=v, para_birimi='MAXIPUAN', islem_turu='diger',
                                      kaynak_sayfa=sno, not_='maxipuan_hareketi'))
                continue
            if re.search(r'HESAPTAN AKTARIM|ÖDEME', acik) and v < 0:
                tur = 'kart_odemesi'
            elif v < 0:
                tur = 'iade'
            elif tno:
                tur = 'taksit'
            elif re.search(r'(?i)faiz|bsmv|kkdf|ücret|aidat', acik):
                tur = 'faiz_ucret'
            elif re.search(r'(?i)nakit', acik):
                tur = 'nakit_cekim'
            else:
                tur = 'harcama'
            islemler.append(satir(tarih=tarih(dt), aciklama_ham=acik.strip(), tutar_tl=v,
                                  orijinal_tutar=orj, para_birimi=pb, islem_turu=tur,
                                  taksit_no=tno or '', taksit_toplam=ttop or '',
                                  taksit_toplam_tutar=sayi(ttut) if ttut else '', kaynak_sayfa=sno))
    # Kasada MaxiPuan kullanimi: ayni gun ayni isyerinde bir alisverisle birlikte gelen eksi satir.
    # TL bakiyeyi dusurmez (mutabakatla dogrulandi); harcama/iade sayilmaz.
    for i in islemler:
        if i['islem_turu'] != 'iade':
            continue
        if any(h is not i and h['islem_turu'] == 'harcama' and h['tarih'] == i['tarih']
               and h['aciklama_ham'] == i['aciklama_ham'] and h['tutar_tl'] > -i['tutar_tl'] for h in islemler):
            i.update(orijinal_tutar=-i['tutar_tl'], tutar_tl=0.0, para_birimi='MAXIPUAN', islem_turu='diger',
                     not_='maxipuan_kullanimi')
    for i in islemler:
        i.update(banka='isbank', kart_son4=son4('isbank'), kaynak_dosya=kaynak)
    if 'borc' in ozet and 'devreden' in ozet:
        ozet['ekstre_net'] = round(ozet['borc'] - ozet['devreden'], 2)
    return islemler, ozet


# ---------------------------------------------------------------- VakifBank Bankomat
V_ISLEM = re.compile(rf'^(\d\d\.\d\d\.\d{{4}}) (.*?) ({TUTAR})(?: ({TUTAR}))?$')
AYLAR = {'Ocak': '01', 'Şubat': '02', 'Mart': '03', 'Nisan': '04', 'Mayıs': '05', 'Haziran': '06',
         'Temmuz': '07', 'Ağustos': '08', 'Eylül': '09', 'Ekim': '10', 'Kasım': '11', 'Aralık': '12'}


def vakifbank(yol, kaynak):
    islemler, ozet = [], {}
    kart = ''
    for sno, t in sayfalar(yol):
        if t is None:
            continue
        m = re.search(r'Dönem : (\w+)-(\d{4})', t)
        if m:
            ozet['donem'] = f'{m.group(2)}-{AYLAR.get(m.group(1), "??")}'
        m = re.search(rf'Toplam Alışveriş Tutarı : ({TUTAR})', t)
        if m:
            ozet['ekstre_harcama'] = sayi(m.group(1))
            ozet['ekstre_net'] = sayi(m.group(1))
        m = re.search(r'\*{4}(\d{4}) numaralı karta', t)
        if m:
            kart = m.group(1)
        for ln in t.splitlines():
            m = V_ISLEM.match(ln)
            if not m:
                continue
            dt, acik, tut, _ = m.groups()
            v = sayi(tut)
            tur = 'nakit_cekim' if re.search(r'(?i)atm|nakit', acik) else 'harcama'
            if re.search(r'(?i)iade|iptal', acik):
                tur, v = 'iade', -abs(v)
            islemler.append(satir(tarih=tarih(dt), aciklama_ham=acik, tutar_tl=v,
                                  islem_turu=tur, kaynak_sayfa=sno))
    for i in islemler:
        i.update(banka='vakifbank', kart_son4=kart or 'bankomat', kaynak_dosya=kaynak)
    return islemler, ozet


# ---------------------------------------------------------------- Akbank Axess
# Metin EBCDIC (cp1026) kodlu yazitipiyle gelir; akbank_metin.py cozer. Sayilar Ingilizce bicimde: 12,494.92
EN = r'\d{1,3}(?:,\d{3})*\.\d{2}'
A_ISLEM = re.compile(rf'^(\d\d/\d\d/\d{{4}})\s*(.*?)\s*({EN})(\(-\))?')
A_TAKSIT = re.compile(rf'^(\d\d/\d\d/\d{{4}})\s*(.*?)\s*\(\s*({EN}) TL(?: \+Vade Fark.)?\)\s*(\d+)/(\d+)\.taksit\s+({EN})')


def en_sayi(s):
    return round(float(s.replace(',', '')), 2)


def akbank_aciklama(s):
    s = re.sub(r'Ã.|[^\x20-\x7E]', 'İ', s)
    s = s.replace('"', 'Ü').replace('[', 'Ç').replace('#', 'Ö').replace('~', 'ö').replace('\\', 'ü').replace('{', 'ç')
    return re.sub(r'\s{2,}', ' ', s).strip()


def ay_ekle(t, n):
    y, a, g = (int(x) for x in t.split('-'))
    a += n
    y, a = y + (a - 1) // 12, (a - 1) % 12 + 1
    return f'{y:04d}-{a:02d}-{min(g, 28 if a == 2 else 30 if a in (4, 6, 9, 11) else 31):02d}'


def akbank(yol, kaynak):
    import akbank_metin as am
    islemler, ozet = [], {}
    for sno, t in sayfalar(yol):
        if t is None:
            continue
        for ln in am.satirlar_coz(t):
            m = re.search(r'Ekstre D.nemi\s*(\d\d/\d\d/\d{4})-(\d\d/\d\d/\d{4})', ln)
            if m:
                ozet['donem_basi'], ozet['donem_sonu'] = tarih(m.group(1)), tarih(m.group(2))
                continue
            m = re.search(rf'nceki D.nem Hesap .zeti Bakiyesi\s*({EN})(\(-\))?', ln)
            if m:
                v = en_sayi(m.group(1))
                ozet['devreden'] = -v if m.group(2) else v
                continue
            m = re.match(rf'^Genel Toplam\s*({EN})(\(-\))?', ln)
            if m:
                v = en_sayi(m.group(1))
                ozet['borc'] = -v if m.group(2) else v
                continue
            mt = A_TAKSIT.match(ln)
            if mt:
                dt, acik, toplam, top, no, tut = mt.groups()
                ilk = tarih(dt)
                t_tarih = ay_ekle(ilk, int(no) - 1)
                vade = 'Vade Fark' in ln
                islemler.append(satir(tarih=t_tarih, aciklama_ham=akbank_aciklama(acik), tutar_tl=en_sayi(tut),
                                      islem_turu='taksit', taksit_no=no, taksit_toplam=top,
                                      taksit_toplam_tutar=en_sayi(toplam), kaynak_sayfa=sno,
                                      not_=f'ilk_islem={ilk}' + (';vade_farki_dahil' if vade else '')))
                continue
            m = A_ISLEM.match(ln)
            if not m:
                continue
            dt, acik, tut, eksi = m.groups()
            acik = akbank_aciklama(acik)
            v = en_sayi(tut)
            if re.search(r'(?i)chip-?para', acik):
                tur, v = 'diger', -v if eksi else v
            elif eksi and re.search(r'deme.*ekk', acik):
                tur, v = 'kart_odemesi', -v
            elif eksi:
                tur, v = 'iade', -v
                acik = re.sub(r'-iade$', '', acik).strip()
            elif re.search(r'(?i)faiz|bsmv|kkdf|ücret|ucret|aidat', acik):
                tur = 'faiz_ucret'
            elif re.search(r'(?i)nakit', acik):
                tur = 'nakit_cekim'
            else:
                tur = 'harcama'
            islemler.append(satir(tarih=tarih(dt), aciklama_ham=acik, tutar_tl=v, islem_turu=tur,
                                  kaynak_sayfa=sno))
    # taksit tarihini ekstre donemine sabitle
    for i in islemler:
        if i['islem_turu'] == 'taksit' and 'donem_basi' in ozet:
            i['tarih'] = min(max(i['tarih'], ozet['donem_basi']), ozet['donem_sonu'])
        i.update(banka='akbank', kart_son4=son4('akbank'), kaynak_dosya=kaynak)
    if 'borc' in ozet and 'devreden' in ozet:
        ozet['ekstre_net'] = round(ozet['borc'] - ozet['devreden'], 2)
    return islemler, ozet


PARSERLAR = {'ziraat': ziraat, 'isbank': isbank, 'vakifbank': vakifbank, 'akbank': akbank}


def kapsam_araligi(banka, oz):
    """Ekstrenin kapsadigi islem tarihi araligi (uygulamadaki 'veri eksik' uyarilari icin)."""
    import calendar
    from datetime import date, timedelta
    if oz.get('donem_basi'):
        return oz['donem_basi'], oz['donem_sonu']
    if banka == 'vakifbank' and oz.get('donem'):
        y, a = (int(x) for x in oz['donem'].split('-'))
        return f'{y:04d}-{a:02d}-01', f'{y:04d}-{a:02d}-{calendar.monthrange(y, a)[1]:02d}'
    if oz.get('donem_sonu'):
        son = date.fromisoformat(oz['donem_sonu'])
        y, a = (son.year, son.month - 1) if son.month > 1 else (son.year - 1, 12)
        bas = date(y, a, min(son.day, calendar.monthrange(y, a)[1])) + timedelta(days=1)
        return bas.isoformat(), son.isoformat()
    return '', ''


def main():
    tum, mutabakat, bos_sayfa = [], [], []
    gorulen_donem = {}
    for banka, yol in kaynak_klasorleri():
        if banka not in PARSERLAR:
            print('ayristirici yok:', banka, yol.name)
            continue
        kaynak = str(yol.relative_to(BASE)).replace('\\', '/')
        for sno, t in sayfalar(yol):
            if t is None:
                bos_sayfa.append(f'{kaynak}#{sno}')
        isl, oz = PARSERLAR[banka](yol, kaynak)
        donem_anahtar = (banka, oz.get('donem_sonu') or oz.get('donem'))
        if donem_anahtar[1] and donem_anahtar in gorulen_donem:
            # Ayni donemin ikinci kopyasi (or. bankanin maili + kullanicinin gonderdigi PDF): ilki (raw/) esas alinir
            print('ayni donem ikinci kez geldi, atlandi:', kaynak, '| esas:', gorulen_donem[donem_anahtar])
            continue
        gorulen_donem[donem_anahtar] = kaynak
        tum += isl
        hes_net = round(sum(i['tutar_tl'] for i in isl), 2)
        hes_harc = round(sum(i['tutar_tl'] for i in isl
                             if i['islem_turu'] not in ('kart_odemesi', 'iade')), 2)
        ekstre = oz.get('ekstre_net')
        basi, sonu = kapsam_araligi(banka, oz)
        mutabakat.append({
            'banka': banka,
            'donem': oz.get('donem_sonu') or oz.get('donem', ''),
            'kapsam_basi': basi, 'kapsam_sonu': sonu,
            'kaynak_dosya': kaynak,
            'islem_sayisi': len(isl),
            'ekstre_toplami': '' if ekstre is None else f'{ekstre:.2f}',
            'hesaplanan_toplam': f'{hes_net:.2f}',
            'fark': '' if ekstre is None else f'{round(hes_net - ekstre, 2):.2f}',
            'ekstre_harcama_faiz': '' if oz.get('ekstre_harcama') is None else f"{oz['ekstre_harcama']:.2f}",
            'hesaplanan_harcama_faiz': f'{hes_harc:.2f}',
            'aciklama': 'net = donem borcu - devreden (odemeler/iadeler dahil); vakifbank: toplam alisveris',
        })

    # Tekrar kontrolu: ayni (tarih, tutar, aciklama, kart) farkli dosyalarda -> tekrar, birini at.
    gorulen, temiz = {}, []
    for i in tum:
        k = (i['tarih'], i['tutar_tl'], i['aciklama_ham'], i['kart_son4'])
        if k in gorulen and gorulen[k] != i['kaynak_dosya']:
            print('ardisik ekstrelerde tekrar, atlandi:', k)
            continue
        if k in gorulen:
            i['not_'] = (i['not_'] + ';ayni_gun_ayni_tutar_kontrol_et').strip(';')
        gorulen.setdefault(k, i['kaynak_dosya'])
        temiz.append(i)

    out = BASE / 'output'
    out.mkdir(exist_ok=True)
    alanlar = list(temiz[0].keys())
    with open(out / 'islemler_ham.csv', 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=alanlar)
        w.writeheader()
        w.writerows(temiz)
    with open(out / 'mutabakat.csv', 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.DictWriter(f, fieldnames=list(mutabakat[0].keys()))
        w.writeheader()
        w.writerows(mutabakat)
    print('islem:', len(temiz), '| metinsiz sayfa:', bos_sayfa or 'yok')
    for m in mutabakat:
        print(f"{m['banka']:9} {m['donem']:10} n={m['islem_sayisi']:3} ekstre={m['ekstre_toplami']:>10} "
              f"hesap={m['hesaplanan_toplam']:>10} fark={m['fark']:>7} | harcama ekstre={m['ekstre_harcama_faiz']:>9} hesap={m['hesaplanan_harcama_faiz']:>9}")


if __name__ == '__main__':
    main()
