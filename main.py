import os
import requests
from datetime import datetime, date
import schedule
import time

# ============ CONFIG ============
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")
CODPILOT_EMAIL = os.environ.get("CODPILOT_EMAIL", "ridhalounis01@gmail.com")
CODPILOT_PASSWORD = os.environ.get("CODPILOT_PASSWORD", "QBP7WlmHp6uH")
CODPILOT_URL = "https://patroni.codpilot.net"
ZR_TOKEN = os.environ.get("ZR_TOKEN")
HEURE_RAPPORT = os.environ.get("HEURE_RAPPORT", "08:00")

PRODUITS_SHEET_ID = "1mDixGF9k9cizc3fJdNMZqmugxWSjWPnA7BDINfzuRNk"
CHARGES_SHEET_ID = "1mHWleQf1JTD12vfqtXPye2qQQwUjI1Vf7bXI07flZ6w"

ZR_BASE = "https://api.zrexpress.app"
ZR_VERSION = "v1"

# Token global — يتجدد تلقائياً
codpilot_token = None
codpilot_session = None

# ============ TELEGRAM ============
def send_telegram(message):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    try:
        requests.post(url, json={
            "chat_id": TELEGRAM_CHAT_ID,
            "text": message,
            "parse_mode": "HTML"
        }, timeout=10)
    except Exception as e:
        print(f"Telegram error: {e}")

# ============ CODPILOT LOGIN AUTOMATIQUE ============
def codpilot_login():
    global codpilot_token, codpilot_session
    print(f"[{datetime.now()}] CodPilot login...")
    
    session = requests.Session()
    
    # 1. جيب CSRF token أولاً
    try:
        r = session.get(f"{CODPILOT_URL}/login", timeout=15)
        csrf = None
        for line in r.text.split("\n"):
            if "csrf" in line.lower() and "content" in line.lower():
                import re
                match = re.search(r'content="([^"]+)"', line)
                if match:
                    csrf = match.group(1)
                    break
    except Exception as e:
        print(f"CSRF error: {e}")
        csrf = None

    # 2. Login
    try:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": f"{CODPILOT_URL}/login",
        }
        if csrf:
            headers["X-CSRF-TOKEN"] = csrf

        payload = {
            "email": CODPILOT_EMAIL,
            "password": CODPILOT_PASSWORD,
        }

        r = session.post(
            f"{CODPILOT_URL}/api/auth/login",
            json=payload,
            headers=headers,
            timeout=15
        )
        
        print(f"Login status: {r.status_code}")
        
        if r.status_code == 200:
            data = r.json()
            # جيب التوكن من الـ response
            token = data.get("token", data.get("access_token", data.get("data", {}).get("token")))
            if token:
                codpilot_token = token
                # جيب الـ session من الـ cookies
                for cookie in session.cookies:
                    if "session" in cookie.name.lower():
                        codpilot_session = cookie.value
                print(f"✅ Login successful! Token: {token[:20]}...")
                return True
            else:
                print(f"No token in response: {data}")
        else:
            print(f"Login failed: {r.status_code} — {r.text[:200]}")
            
        # جرب endpoint ثاني
        r2 = session.post(
            f"{CODPILOT_URL}/login",
            json=payload,
            headers=headers,
            timeout=15
        )
        print(f"Login2 status: {r2.status_code} — {r2.text[:200]}")
        
    except Exception as e:
        print(f"Login error: {e}")
    
    return False

def get_codpilot_headers():
    return {
        "Authorization": f"Bearer {codpilot_token}",
        "Accept": "application/json",
        "X-Requested-With": "XMLHttpRequest",
        "Cookie": f"codpilot_session={codpilot_session}" if codpilot_session else "",
    }

def get_codpilot_stats():
    global codpilot_token
    
    # إذا ما عندناش token، سجل دخول
    if not codpilot_token:
        if not codpilot_login():
            return None
    
    url = f"{CODPILOT_URL}/api/order/sidebar_status_counts"
    
    try:
        r = requests.get(url, headers=get_codpilot_headers(), timeout=15)
        
        if r.status_code == 200:
            return r.json()
        elif r.status_code in [401, 403]:
            # Token منتهي — سجل دخول مجدداً
            print("Token expired, re-logging...")
            codpilot_token = None
            if codpilot_login():
                r2 = requests.get(url, headers=get_codpilot_headers(), timeout=15)
                if r2.status_code == 200:
                    return r2.json()
        
        print(f"CodPilot stats error: {r.status_code} — {r.text[:100]}")
        return None
        
    except Exception as e:
        print(f"CodPilot error: {e}")
        return None

# ============ GOOGLE SHEETS ============
def read_sheet(sheet_id):
    url = f"https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv"
    try:
        r = requests.get(url, timeout=10)
        lines = r.text.strip().split("\n")
        headers = [h.strip().strip('"') for h in lines[0].split(",")]
        rows = []
        for line in lines[1:]:
            vals = [v.strip().strip('"') for v in line.split(",")]
            if len(vals) == len(headers):
                rows.append(dict(zip(headers, vals)))
        return rows
    except Exception as e:
        print(f"Sheet error: {e}")
        return []

def parse_price(val):
    try:
        return float(str(val).replace(" ", "").replace(",", ".").replace("DA", "").strip())
    except:
        return 0.0

# ============ ZREXPRESS API ============
def get_zr_headers():
    return {
        "Authorization": f"Bearer {ZR_TOKEN}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

def get_zr_parcels_today():
    url = f"{ZR_BASE}/api/{ZR_VERSION}/orders/search"
    today = date.today().isoformat()
    payload = {"page": 1, "size": 200, "fromDate": today, "toDate": today}
    
    try:
        r = requests.post(url, headers=get_zr_headers(), json=payload, timeout=15)
        if r.status_code == 200:
            data = r.json()
            parcels = data.get("data", data.get("parcels", []))
            stats = {"livré": 0, "retourné": 0, "en_livraison": 0, "total": len(parcels), "frais_livraison_total": 0}
            for p in parcels:
                state = str(p.get("state", p.get("status", ""))).lower()
                frais = parse_price(p.get("deliveryFee", p.get("delivery_fee", 0)))
                if any(x in state for x in ["livr", "delivered"]):
                    stats["livré"] += 1
                    stats["frais_livraison_total"] += frais
                elif any(x in state for x in ["retour", "return"]):
                    stats["retourné"] += 1
                elif any(x in state for x in ["cours", "transit", "dispatch"]):
                    stats["en_livraison"] += 1
            return stats
        print(f"ZR error: {r.status_code}")
    except Exception as e:
        print(f"ZR error: {e}")
    return None

# ============ CALCULS ============
def calculate_charges(charges):
    total_jour = 0
    frais_emballage = 50
    for c in charges:
        montant = parse_price(c.get("montant", 0))
        type_c = c.get("type", "mensuel").lower()
        if type_c == "mensuel":
            total_jour += montant / 30
        elif type_c == "quotidien":
            total_jour += montant
        elif type_c == "par_commande":
            frais_emballage = montant
    return total_jour, frais_emballage

# ============ RAPPORT ============
def generer_rapport():
    print(f"[{datetime.now()}] Génération du rapport...")

    stats_cp = get_codpilot_stats()
    produits = read_sheet(PRODUITS_SHEET_ID)
    charges = read_sheet(CHARGES_SHEET_ID)
    stats_zr = get_zr_parcels_today()

    if not stats_cp:
        send_telegram("⚠️ <b>Erreur CodPilot</b> — Login échoué\nVérifiez les credentials")
        return

    nouvelles = int(stats_cp.get("new", 0))
    en_cours = int(stats_cp.get("under_process", 0))
    confirmees = int(stats_cp.get("confirmed", 0))
    suivi = int(stats_cp.get("follow", 0))
    terminees = int(stats_cp.get("completed", 0))
    annulees = int(stats_cp.get("cancelled", 0))
    total = int(stats_cp.get("all", 0))
    total_traitees = confirmees + annulees
    taux_conf = round((confirmees / total_traitees * 100) if total_traitees > 0 else 0, 1)

    zr_livre = zr_retourne = zr_en_cours = zr_total = taux_livraison = 0
    if stats_zr:
        zr_livre = stats_zr.get("livré", 0)
        zr_retourne = stats_zr.get("retourné", 0)
        zr_en_cours = stats_zr.get("en_livraison", 0)
        zr_total = stats_zr.get("total", 0)
        zr_tf = zr_livre + zr_retourne
        taux_livraison = round((zr_livre / zr_tf * 100) if zr_tf > 0 else 0, 1)

    charges_jour, frais_emballage = calculate_charges(charges)
    produits_actifs = [p for p in produits if p.get("actif", "oui").lower() == "oui"]

    lignes_produits = ""
    for p in produits_actifs:
        nom = p.get("nom_produit", "?")
        prix_achat = parse_price(p.get("prix_achat", 0))
        prix_vente = parse_price(p.get("prix_vente", 0))
        tarif_moy = 750
        marge_brute = prix_vente - prix_achat - tarif_moy - frais_emballage
        charges_cmd = charges_jour / max(zr_livre, 1) if zr_livre > 0 else charges_jour / 10
        marge_nette = marge_brute - charges_cmd
        roi = round((marge_nette / (prix_achat + tarif_moy) * 100) if (prix_achat + tarif_moy) > 0 else 0, 1)
        signal = "🚀 SCALE" if roi >= 150 else "✅ BON" if roi >= 80 else "⚠️ SURVEILLER" if roi >= 40 else "❌ STOP"
        lignes_produits += f"\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n📦 <b>{nom[:35]}</b>\n💰 Vente: {int(prix_vente):,} | Achat: {int(prix_achat):,} DA\n🚚 Livraison moy: {int(tarif_moy):,} DA\n📊 Marge brute: <b>{int(marge_brute):,} DA</b>\n📊 Marge nette: <b>{int(marge_nette):,} DA</b>\n📈 ROI: <b>{roi}%</b> {signal}"

    profit_brut = profit_net = 0
    if produits_actifs and zr_livre > 0:
        marge_moy = sum(parse_price(p.get("prix_vente", 0)) - parse_price(p.get("prix_achat", 0)) - 750 - frais_emballage for p in produits_actifs) / len(produits_actifs)
        profit_brut = marge_moy * zr_livre
        profit_net = profit_brut - charges_jour

    today = datetime.now().strftime("%d/%m/%Y")
    msg = f"""📊 <b>RAPPORT — {today}</b>
━━━━━━━━━━━━━━━━━━━━

📋 <b>CODPILOT</b>
🆕 Nouvelles: <b>{nouvelles}</b>
⏳ En cours: <b>{en_cours}</b>
✅ Confirmées: <b>{confirmees}</b>
🚚 En suivi: <b>{suivi}</b>
🏁 Terminées: <b>{terminees}</b>
❌ Annulées: <b>{annulees}</b>
📦 Total: <b>{total}</b>
🎯 Taux confirmation: <b>{taux_conf}%</b>

🚚 <b>ZREXPRESS</b>
✅ Livré aujourd'hui: <b>{zr_livre}</b>
↩️ Retourné: <b>{zr_retourne}</b>
🔄 En cours: <b>{zr_en_cours}</b>
📈 Taux livraison: <b>{taux_livraison}%</b>

💰 <b>FINANCES DU JOUR</b>
💵 Profit brut: <b>{int(profit_brut):,} DA</b>
💸 Charges: <b>{int(charges_jour):,} DA</b>
🟢 Profit net: <b>{int(profit_net):,} DA</b>

🛍️ <b>PRODUITS</b>{lignes_produits}

━━━━━━━━━━━━━━━━━━━━
⏰ {datetime.now().strftime("%H:%M")}"""

    send_telegram(msg)
    print(f"[{datetime.now()}] Rapport envoyé ✅")

def run():
    print(f"🚀 Patroni Bot démarré — rapport à {HEURE_RAPPORT}")
    codpilot_login()
    send_telegram("🤖 <b>Patroni Bot — Login automatique activé!</b>\nPlus besoin de renouveler le token 🔄✅")
    generer_rapport()
    schedule.every().day.at(HEURE_RAPPORT).do(generer_rapport)
    # تجديد Login كل 6 ساعات تلقائياً
    schedule.every(6).hours.do(codpilot_login)
    while True:
        schedule.run_pending()
        time.sleep(60)

if __name__ == "__main__":
    run()
