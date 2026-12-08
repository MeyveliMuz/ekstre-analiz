"""Kisisel ayarlari okur. ayarlar.json depoya girmez; yoksa ayarlar.ornek.json kullanilir."""
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent
_yol = BASE / 'ayarlar.json'
if not _yol.exists():
    _yol = BASE / 'ayarlar.ornek.json'
A = json.loads(_yol.read_text(encoding='utf-8'))

BASLANGIC = A.get('baslangic', '2026/05/01')            # Gmail aramasi icin YYYY/MM/DD
KART = A.get('kartlar', {})                              # banka -> kart son 4 hane
HARIC_BANKALAR = set(A.get('haric_bankalar', []))        # uygulamada gosterilmeyecek bankalar
EK_NOTLAR = A.get('ek_notlar', [])                       # uygulamadaki "Notlar" bolumune eklenir


def son4(banka, varsayilan=''):
    return KART.get(banka, varsayilan)


def kural_dosyasi():
    k = BASE / 'category_rules.csv'
    return k if k.exists() else BASE / 'category_rules.ornek.csv'
