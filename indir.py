"""Gmail'den banka ekstresi eklerini salt-okuma yetkisiyle indirir (birikimli).

- Yalnizca gmail.readonly kapsami kullanilir; mail degistirilmez.
- Daha once indirilmis mesajlar (dosya adindaki mesaj kimligiyle) tekrar indirilmez.
- Token/sir degerleri ekrana veya loga yazilmaz.
"""
import base64
import csv
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

from google.auth.exceptions import RefreshError
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
BASE = Path(__file__).resolve().parent
TR = timezone(timedelta(hours=3))
from ayarlar import BASLANGIC, son4

# (banka, kart_son4, klasor, sorgu, tarih_konudan)
KAYNAKLAR = [
    ("ziraat", son4("ziraat"), "raw",
     f'from:ziraat@ileti.ziraatbank.com.tr subject:"E-Ekstre Servisi" after:{BASLANGIC}', False),
    ("isbank", son4("isbank"), "raw",
     f'from:bilgilendirme@ileti.isbank.com.tr subject:"Hesap Özeti" after:{BASLANGIC}', False),
    # Kullanicinin isCep'ten kendine gonderdigi Is Bankasi ekstreleri
    ("isbank", son4("isbank"), "manual",
     f'from:me filename:pdf "Hesap Özeti" {son4("isbank")} -Axess after:{BASLANGIC}', False),
    # Akbank'in kendi maillerinde PDF yok (yalnizca bildirim); kayit icin taranir.
    ("akbank", son4("akbank"), "raw",
     f'from:axess@bireysel.akbank.com (subject:"Hesap Özetiniz" OR subject:"Hesap Özeti") after:{BASLANGIC}', False),
    # Kullanicinin Akbank uygulamasindan kendine gonderdigi ekstreler
    ("akbank", son4("akbank"), "manual",
     f'from:me subject:"Axess Hesap Özetiniz" filename:pdf after:{BASLANGIC}', True),
    ("vakifbank", "bankomat", "raw",
     f'from:ekstre@vakifbank.com.tr subject:"Bankomat Kart Alışveriş Özetiniz" after:{BASLANGIC}', False),
]


def servis():
    token_yolu = BASE / "token.json"
    creds = None
    if token_yolu.exists():
        creds = Credentials.from_authorized_user_file(str(token_yolu), SCOPES)
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError:
            # Google "Testing" durumundaki uygulamalarda yenileme belirteci 7 gunde gecersizlesir.
            print("Gmail izni yenilenmeli: tarayicida izin sayfasi aciliyor...")
            creds = None
    if not creds or not creds.valid:
        flow = InstalledAppFlow.from_client_secrets_file(str(BASE / "credentials.json"), SCOPES)
        creds = flow.run_local_server(port=0, open_browser=True, timeout_seconds=600)
    token_yolu.write_text(creds.to_json(), encoding="utf-8")
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def tum_mesajlar(svc, sorgu):
    ids, token = [], None
    while True:
        r = svc.users().messages().list(userId="me", q=sorgu, pageToken=token, maxResults=100).execute()
        ids += [m["id"] for m in r.get("messages", [])]
        token = r.get("nextPageToken")
        if not token:
            return ids


def parcalar(payload):
    yield payload
    for p in payload.get("parts", []) or []:
        yield from parcalar(p)


def mevcut_dosyalar(mid):
    return sorted(BASE.glob(f"raw/*/*_{mid}*.pdf")) + sorted(BASE.glob(f"manual/*/*_{mid}*.pdf"))


def calistir():
    svc = servis()
    satirlar, ozet = [], {}
    for banka, son4, klasor, sorgu, tarih_konudan in KAYNAKLAR:
        ids = tum_mesajlar(svc, sorgu)
        o = ozet.setdefault(banka, {"mail": 0, "pdf": 0, "yeni": 0})
        o["mail"] += len(ids)
        hedef = BASE / klasor / banka
        hedef.mkdir(parents=True, exist_ok=True)
        for mid in ids:
            m = svc.users().messages().get(userId="me", id=mid, format="full").execute()
            h = {x["name"].lower(): x["value"] for x in m["payload"].get("headers", [])}
            tarih = datetime.fromtimestamp(int(m["internalDate"]) / 1000, TR).strftime("%Y-%m-%d")
            if tarih_konudan:
                mk = re.search(r"(\d\d)\.(\d\d)\.(\d{4})", h.get("subject", ""))
                if mk:
                    tarih = f"{mk.group(3)}-{mk.group(2)}-{mk.group(1)}"
            onceki = mevcut_dosyalar(mid)
            ekler = [p for p in parcalar(m["payload"]) if p.get("filename")]
            kayitlar, durumlar = [], []
            if onceki:
                kayitlar = [str(p.relative_to(BASE)).replace("\\", "/") for p in onceki]
                durumlar = ["pdf_indirildi"] * len(onceki)
            else:
                sira = 0
                for p in ekler:
                    ad = p["filename"]
                    if not ad.lower().endswith(".pdf"):
                        durumlar.append(f"pdf_degil:{ad}")
                        continue
                    body = p.get("body", {})
                    veri = svc.users().messages().attachments().get(
                        userId="me", messageId=mid, id=body["attachmentId"]).execute()["data"] \
                        if "attachmentId" in body else body.get("data", "")
                    icerik = base64.urlsafe_b64decode(veri)
                    if not icerik.startswith(b"%PDF"):
                        durumlar.append(f"pdf_basligi_yok:{ad}")
                        continue
                    sira += 1
                    yol = hedef / f"{tarih}_{son4}_{mid}{'' if sira == 1 else f'_{sira}'}.pdf"
                    yol.write_bytes(icerik)
                    o["yeni"] += 1
                    kayitlar.append(str(yol.relative_to(BASE)).replace("\\", "/"))
                    durumlar.append("pdf_indirildi")
                if not ekler:
                    durumlar.append("ek_yok")
            o["pdf"] += len(kayitlar)
            satirlar.append({
                "tarih": tarih, "banka": banka, "gonderen": h.get("from", ""),
                "konu": h.get("subject", ""), "mesaj_id": mid,
                "ek_durumu": ";".join(durumlar), "kayit_yolu": ";".join(kayitlar),
            })
    (BASE / "output").mkdir(exist_ok=True)
    with open(BASE / "output" / "manifest.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=["tarih", "banka", "gonderen", "konu", "mesaj_id", "ek_durumu", "kayit_yolu"])
        w.writeheader()
        w.writerows(sorted(satirlar, key=lambda r: (r["banka"], r["tarih"])))
    for b, o in ozet.items():
        print(f"{b}: {o['mail']} mail, {o['pdf']} pdf ({o['yeni']} yeni)")
    return ozet


if __name__ == "__main__":
    calistir()
    sys.exit(0)
