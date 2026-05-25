import os
import requests
from datetime import datetime, date
import schedule
import time

# ============ CONFIG ============
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")
CODPILOT_TOKEN = os.environ.get("CODPILOT_TOKEN")
CODPILOT_SESSION = os.environ.get("CODPILOT_SESSION")
ZR_TOKEN = os.environ.get("ZR_TOKEN")
ZR_TENANT_ID = os.environ.get("ZR_TENANT_ID")
HEURE_RAPPORT = os.environ.get("HEURE_RAPPORT", "08:00")

PRODUITS_SHEET_ID = "1mDixGF9k9cizc3fJdNMZqmugxWSjWPnA7BDINfzuRNk"
CHARGES_SHEET_ID = "1mHWleQf1JTD12vfqtXPye2qQQwUjI1Vf7bXI07flZ6w"

ZR_BASE = "https://api.zrexpress.app"
ZR_VERSION = "v1"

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

# ============ CODPILOT API ============
def get_codpilot_stats():
    url = "https://patroni.codpilot.net/api/order/sidebar_status_counts"
    headers = {
        "Authorization": f"Bearer {CODPILOT_TOKEN}",
        "Accept": "application/json",
        "X-Requested-With": "XMLHttpRequest",
        "Cookie": f"codpilot_session={CODPILOT_SESSION}",
    }
    try:
        r = requests.get(url, headers=headers, timeout=15)
        if r.status_code == 200:
            return r.json()
        print(f"CodPilot stats error: {r.status_code}")
        return None
    except Exception as e:
        print(f"CodPilot error: {e}")
        return None

def get_codpilot_orders_today(status="completed"):
    """جيب الطلبيات المكتملة اليوم من CodPilot"""
    url = f"https://patroni.codpilot.net/api/order?status={status}&page=1&size=100"
    headers = {
        "Authorization": f"Bearer {CODPILOT_TOKEN}",
        "Accept": "application/json",
        "X-Requested-With": "XMLHttpRequest",
        "Cookie": f"codpilot_session={CODPILOT_SESSION}",
    }
    try:
        r = requests.get(url, headers=headers, timeout=15)
        if r.status_code == 200:
            data = r.json()
            today = date.today().isoformat()
            orders = data.get("data", data.get("orders", data if isinstance(data, list) else []))
            today_orders = []
            for o in orders:
                updated = o.get("updated_at", o.get("updatedAt", ""))
                if today in str(updated):
                    today_orders.append(o)
            return today_orders, orders
        return [], []
    except Exception as e:
        print(f"CodPilot orders error: {e}")
        return [], []

# ============ ZREXPRESS API ============
def get_zr_headers():
    return {
        "Authorization": f"Bearer {ZR_TOKEN}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

def get_zr_stats_today():
    """جيب إحصائيات ZRExpress اليومية حسب الحالة"""
    url = f"{ZR_BASE}/api/{ZR_VERSION}/orders/stats"
    today = date.today().isoformat()
    
    try:
        # جرب endpoint الإحصائيات
        r = requests.get(url, headers=get_zr_headers(), timeout=15)
        if r.status_code == 200:
            return r.json()
    except:
        pass
    
    # إذا ما شتغلش، نستخدم search
    return get_zr_parcels_today()

def get_zr_parcels_today():
    """جيب الطرود اليومية من ZRExpress"""
    url = f"{ZR_BASE}/api/{ZR_VERSION}/orders/search"
    today = date.today().isoformat()
    
    payload = {
        "page": 1,
        "size": 200,
        "fromDate": today,
        "toDate": today,
    }
    
    try:
        r = requests.post(url, headers=get_zr_headers(), json=payload, timeout=15)
        if r.status_code == 200:
            data = r.json()
            parcels = data.get("data", data.get("parcels", []))
            
            stats = {
                "livré": 0,
                "retourné": 0,
                "en_livraison": 0,
                "autres": 0,
                "total": len(parcels),
                "montant_total": 0,
                "frais_livraison_total": 0,
            }
            
            for p in parcels:
                state = str(p.get("state", p.get("status", ""))).lower()
                montant = parse_price(p.get("price", p.get("amount", 0)))
                frais = parse_price(p.get("deliveryFee", p.get("delivery_fee", 0)))
                
                if any(x in state for x in ["livr", "delivered", "7"]):
                    stats["livré"] += 1
                    stats["montant_total"] += montant
                    stats["frais_livraison_total"] += frais
                elif any(x in state for x in ["retour", "return", "6"]):
                    stats["retourné"] += 1
                elif any(x in state for x in ["cours", "transit", "dispatch", "4", "5"]):
                    stats["en_livraison"] += 1
                else:
                    stats["autres"] += 1
            
            return stats
    except Exception as e:
        print(f"ZR parcels error: {e}")
    
    return None

def get_zr_parcels_stats_by_state():
    """جيب إحصائيات ZRExpress الكاملة حسب الحالة"""
    url = f"{ZR_BASE}/api/{ZR_VERSION}/orders/stats/state"
    try:
        r = requests.get(url, headers=get_zr_headers(), timeout=15)
        if r.status_code == 200:
            return r.json()
    except Exception as e:
        print(f"ZR stats error: {e}")
    return None

# ============ CALCULS ============
def calculate_charges_journalieres(charges):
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

# ============ RAPPORT PRINCIPAL ============
def generer_rapport():
    print(f"[{datetime.now()}] Génération du rapport...")

    # جيب البيانات
    stats_codpilot = get_codpilot_stats()
    produits = read_sheet(PRODUITS_SHEET_ID)
    charges = read_sheet(CHARGES_SHEET_ID)
    stats_zr = get_zr_parcels_today()

    if not stats_codpilot:
        send_telegram("⚠️ Erreur CodPilot — vérifiez la connexion")
        return

    # Stats CodPilot
    nouvelles = int(stats_codpilot.get("new", 0))
    en_cours = int(stats_codpilot.get("under_process", 0))
    confirmees = int(stats_codpilot.get("confirmed", 0))
    suivi = int(stats_codpilot.get("follow", 0))
    terminees = int(stats_codpilot.get("completed", 0))
    annulees = int(stats_codpilot.get("cancelled", 0))
    total = int(stats_codpilot.get("all", 0))

    total_traitees = confirmees + annulees
    taux_conf = round((confirmees / total_traitees * 100) if total_traitees > 0 else 0, 1)

    # Stats ZRExpress
    zr_livre = 0
    zr_retourne = 0
    zr_en_cours = 0
    zr_total = 0
    frais_livraison_total = 0
    taux_livraison = 0

    if stats_zr:
        zr_livre = stats_zr.get("livré", 0)
        zr_retourne = stats_zr.get("retourné", 0)
        zr_en_cours = stats_zr.get("en_livraison", 0)
        zr_total = stats_zr.get("total", 0)
        frais_livraison_total = stats_zr.get("frais_livraison_total", 0)
        zr_total_final = zr_livre + zr_retourne
        taux_livraison = round((zr_livre / zr_total_final * 100) if zr_total_final > 0 else 0, 1)

    # Charges
    charges_jour, frais_emballage = calculate_charges_journalieres(charges)

    # Analyse produits
    produits_actifs = [p for p in produits if p.get("actif", "oui").lower() == "oui"]
    lignes_produits = ""
    
    for p in produits_actifs:
        nom = p.get("nom_produit", "?")
        prix_achat = parse_price(p.get("prix_achat", 0))
        prix_vente = parse_price(p.get("prix_vente", 0))
        tarif_moy = 750  # متوسط التوصيل
        
        marge_brute = prix_vente - prix_achat - tarif_moy - frais_emballage
        charges_par_cmd = charges_jour / max(zr_livre, 1) if zr_livre > 0 else charges_jour / 10
        marge_nette = marge_brute - charges_par_cmd
        roi = round((marge_nette / (prix_achat + tarif_moy) * 100) if (prix_achat + tarif_moy) > 0 else 0, 1)

        if roi >= 150:
            signal = "🚀 SCALE"
        elif roi >= 80:
            signal = "✅ BON"
        elif roi >= 40:
            signal = "⚠️ SURVEILLER"
        else:
            signal = "❌ STOP"

        lignes_produits += f"\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n📦 <b>{nom[:35]}</b>\n💰 Vente: {int(prix_vente):,} | Achat: {int(prix_achat):,} DA\n🚚 Livraison moy: {int(tarif_moy):,} DA\n📊 Marge brute: <b>{int(marge_brute):,} DA</b>\n📊 Marge nette: <b>{int(marge_nette):,} DA</b>\n📈 ROI: <b>{roi}%</b> {signal}"

    # Profit total journalier estimé
    if produits_actifs and zr_livre > 0:
        marge_moy = sum(
            parse_price(p.get("prix_vente", 0)) - parse_price(p.get("prix_achat", 0)) - 750 - frais_emballage
            for p in produits_actifs
        ) / len(produits_actifs)
        profit_brut = marge_moy * zr_livre
        profit_net = profit_brut - charges_jour
    else:
        profit_net = 0
        profit_brut = 0

    today = datetime.now().strftime("%d/%m/%Y")
    message = f"""📊 <b>RAPPORT — {today}</b>
━━━━━━━━━━━━━━━━━━━━

📋 <b>CODPILOT — COMMANDES</b>
🆕 Nouvelles: <b>{nouvelles}</b>
⏳ En cours: <b>{en_cours}</b>
✅ Confirmées: <b>{confirmees}</b>
🚚 En suivi: <b>{suivi}</b>
🏁 Terminées: <b>{terminees}</b>
❌ Annulées: <b>{annulees}</b>
📦 Total: <b>{total}</b>
🎯 Taux confirmation: <b>{taux_conf}%</b>

🚚 <b>ZREXPRESS — LIVRAISONS</b>
✅ Livré aujourd'hui: <b>{zr_livre}</b>
↩️ Retourné: <b>{zr_retourne}</b>
🔄 En cours livraison: <b>{zr_en_cours}</b>
📦 Total ZR: <b>{zr_total}</b>
📈 Taux livraison: <b>{taux_livraison}%</b>

💰 <b>FINANCES DU JOUR</b>
💵 Profit brut estimé: <b>{int(profit_brut):,} DA</b>
💸 Charges: <b>{int(charges_jour):,} DA</b>
🟢 Profit net: <b>{int(profit_net):,} DA</b>

🛍️ <b>ANALYSE PRODUITS</b>{lignes_produits}

━━━━━━━━━━━━━━━━━━━━
⏰ {datetime.now().strftime("%H:%M")}"""

    send_telegram(message)
    print(f"[{datetime.now()}] Rapport envoyé ✅")

# ============ MAIN ============
def run():
    print(f"🚀 Patroni Bot démarré — rapport à {HEURE_RAPPORT}")
    send_telegram("🤖 <b>Patroni Bot mis à jour!</b>\nZRExpress connecté ✅\nRapport quotidien programmé 💪")
    generer_rapport()
    schedule.every().day.at(HEURE_RAPPORT).do(generer_rapport)
    while True:
        schedule.run_pending()
        time.sleep(60)

if __name__ == "__main__":
    run()
