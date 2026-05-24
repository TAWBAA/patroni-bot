import os
import requests
from datetime import datetime
import schedule
import time

TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID")
CODPILOT_TOKEN = os.environ.get("CODPILOT_TOKEN")
CODPILOT_SESSION = os.environ.get("CODPILOT_SESSION")
HEURE_RAPPORT = os.environ.get("HEURE_RAPPORT", "08:00")

PRODUITS_SHEET_ID = "1mDixGF9k9cizc3fJdNMZqmugxWSjWPnA7BDINfzuRNk"
CHARGES_SHEET_ID = "1mHWleQf1JTD12vfqtXPye2qQQwUjI1Vf7bXI07flZ6w"
TARIFS_SHEET_ID = "1L07X8qr-PJ395lvN1Ziop90CDdwl0FVs3Ufu_iaEO0I"

def send_telegram(message):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    try:
        requests.post(url, json={"chat_id": TELEGRAM_CHAT_ID, "text": message, "parse_mode": "HTML"}, timeout=10)
    except Exception as e:
        print(f"Telegram error: {e}")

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
        print(f"CodPilot status: {r.status_code}")
        return None
    except Exception as e:
        print(f"CodPilot error: {e}")
        return None

def generer_rapport():
    print(f"[{datetime.now()}] Génération du rapport...")

    stats = get_codpilot_stats()
    produits = read_sheet(PRODUITS_SHEET_ID)
    charges = read_sheet(CHARGES_SHEET_ID)
    tarifs = read_sheet(TARIFS_SHEET_ID)

    if not stats:
        send_telegram("⚠️ Erreur CodPilot — impossible de récupérer les stats")
        return

    nouvelles = stats.get("new", 0)
    en_cours = stats.get("under_process", 0)
    confirmees = stats.get("confirmed", 0)
    suivi = stats.get("follow", 0)
    terminees = stats.get("completed", 0)
    annulees = stats.get("cancelled", 0)
    total = stats.get("all", 0)

    total_traitees = int(confirmees) + int(annulees)
    taux_conf = round((int(confirmees) / total_traitees * 100) if total_traitees > 0 else 0, 1)
    taux_liv = round((int(terminees) / (int(terminees) + int(annulees)) * 100) if (int(terminees) + int(annulees)) > 0 else 0, 1)

    # Charges journalieres
    charges_jour = 0
    frais_emballage = 50
    for c in charges:
        montant = parse_price(c.get("montant", 0))
        type_c = c.get("type", "mensuel").lower()
        if type_c == "mensuel":
            charges_jour += montant / 30
        elif type_c == "quotidien":
            charges_jour += montant
        elif type_c == "par_commande":
            frais_emballage = montant

    # Tarif moyen livraison
    tarif_moy = 0
    if tarifs:
        total_tarif = sum(parse_price(t.get("a_domicile", 0)) for t in tarifs if parse_price(t.get("a_domicile", 0)) > 0)
        count_tarif = len([t for t in tarifs if parse_price(t.get("a_domicile", 0)) > 0])
        tarif_moy = round(total_tarif / count_tarif) if count_tarif > 0 else 750

    # Produits actifs
    lignes_produits = ""
    for p in [p for p in produits if p.get("actif", "oui").lower() == "oui"]:
        nom = p.get("nom_produit", "?")
        prix_achat = parse_price(p.get("prix_achat", 0))
        prix_vente = parse_price(p.get("prix_vente", 0))
        marge = prix_vente - prix_achat - tarif_moy - frais_emballage
        roi = round((marge / (prix_achat + tarif_moy) * 100) if (prix_achat + tarif_moy) > 0 else 0, 1)

        if roi >= 150:
            signal = "🚀 SCALE"
        elif roi >= 80:
            signal = "✅ BON"
        elif roi >= 40:
            signal = "⚠️ SURVEILLER"
        else:
            signal = "❌ STOP"

        lignes_produits += f"\n┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄\n📦 <b>{nom[:40]}</b>\n💰 Vente: {int(prix_vente):,} DA | Achat: {int(prix_achat):,} DA\n🚚 Livraison moy: {int(tarif_moy):,} DA\n📊 Marge/cmd: <b>{int(marge):,} DA</b>\n📈 ROI: <b>{roi}%</b>  {signal}"

    today = datetime.now().strftime("%d/%m/%Y")
    message = f"""📊 <b>RAPPORT — {today}</b>
━━━━━━━━━━━━━━━━━━━━

📋 <b>COMMANDES</b>
🆕 Nouvelles: <b>{nouvelles}</b>
⏳ En cours: <b>{en_cours}</b>
✅ Confirmées: <b>{confirmees}</b>
🚚 En livraison: <b>{suivi}</b>
🏁 Terminées: <b>{terminees}</b>
❌ Annulées: <b>{annulees}</b>
📦 Total: <b>{total}</b>

📈 <b>PERFORMANCE</b>
🎯 Taux confirmation: <b>{taux_conf}%</b>
🚀 Taux livraison: <b>{taux_liv}%</b>

💸 Charges/jour: <b>{int(charges_jour):,} DA</b>

🛍️ <b>PRODUITS</b>{lignes_produits}

━━━━━━━━━━━━━━━━━━━━
⏰ {datetime.now().strftime("%H:%M")}"""

    send_telegram(message)
    print(f"[{datetime.now()}] Rapport envoyé ✅")

def run():
    print(f"🚀 Bot démarré — rapport à {HEURE_RAPPORT}")
    send_telegram("🤖 <b>Patroni Bot activé!</b>\nRapport quotidien programmé ✅")
    generer_rapport()
    schedule.every().day.at(HEURE_RAPPORT).do(generer_rapport)
    while True:
        schedule.run_pending()
        time.sleep(60)

if __name__ == "__main__":
    run()
