"""Aylik rutin: Gmail'den yeni ekstreleri al -> ac -> ayristir -> kategorile -> uygulamayi guncelle -> dogrula.

Kullanim:  python calistir.py [--ac]
  --ac  bitince output/harcama.html dosyasini varsayilan tarayicida acar.
Kayit: output/calisma_log.txt (sifre/token yazilmaz).
"""
import getpass
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

import pikepdf

BASE = Path(__file__).resolve().parent
LOG = BASE / 'output' / 'calisma_log.txt'
PY = sys.executable
try:
    sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception:
    pass


def log(msg):
    satir = f'[{datetime.now():%Y-%m-%d %H:%M:%S}] {msg}'
    print(satir, flush=True)
    LOG.parent.mkdir(exist_ok=True)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(satir + '\n')


def adim(betik):
    log(f'--- {betik}')
    env = dict(os.environ, PYTHONIOENCODING='utf-8')
    p = subprocess.run([PY, '-u', str(BASE / betik)], cwd=BASE, env=env, capture_output=True, text=True, encoding='utf-8')
    for s in (p.stdout + p.stderr).splitlines():
        log('    ' + s)
    if p.returncode != 0:
        raise RuntimeError(f'{betik} hata verdi (kod {p.returncode})')


def sifreleri_ac():
    """Sifreli PDF'leri decrypted/ altina acar. Sifre her banka icin en fazla bir kez sorulur, kaydedilmez."""
    log('--- sifreli PDF kontrolu')
    sifre = {}
    atlanan = 0
    for kok in ('raw', 'manual'):
        for f in sorted((BASE / kok).glob('*/*.pdf')):
            hedef = BASE / 'decrypted' / f.parent.name / f.name
            if hedef.exists():
                continue
            try:
                pikepdf.open(f).close()
                continue  # sifresiz
            except pikepdf.PasswordError:
                pass
            banka = f.parent.name
            if banka not in sifre:
                if sys.stdin is not None and sys.stdin.isatty():
                    sifre[banka] = getpass.getpass(f'{banka} PDF sifresi (bos = atla): ')
                else:
                    sifre[banka] = ''
            if not sifre[banka]:
                log(f'    atlandi (sifreli, sifre verilmedi): {f.relative_to(BASE)}')
                atlanan += 1
                continue
            try:
                with pikepdf.open(f, password=sifre[banka]) as pdf:
                    hedef.parent.mkdir(parents=True, exist_ok=True)
                    pdf.save(hedef)
                log(f'    acildi: {f.relative_to(BASE)}')
            except pikepdf.PasswordError:
                log(f'    sifre yanlis, atlandi: {f.relative_to(BASE)}')
                atlanan += 1
    log(f'    sifreli olup acilamayan: {atlanan}')


def main():
    log('=== Aylik harcama rutini basladi')
    try:
        adim('indir.py')
        sifreleri_ac()
        for b in ('ayristir.py', 'kategorile.py', 'analiz.py', 'uygulama.py', 'dogrula.py'):
            adim(b)
        log('=== Tamamlandi: output/harcama.html guncellendi')
        ok = True
    except Exception as e:  # noqa: BLE001
        log(f'=== HATA: {e}')
        ok = False
    if '--ac' in sys.argv and (BASE / 'output' / 'harcama.html').exists():
        os.startfile(BASE / 'output' / 'harcama.html')  # noqa: S606 (yerel dosya)
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
