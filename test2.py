import requests
import json

BASE = (
    "https://www.viaggiatreno.it/"
    "infomobilita/resteasy/viaggiatreno"
)

stazione = "S01511"
numero = "10276"
timestamp = "1792360800000"

url = f"{BASE}/andamentoTreno/{stazione}/{numero}/{timestamp}"

response = requests.get(
    url,
    headers={
        "User-Agent": "Mozilla/5.0",
        "Accept": "application/json, */*",
        "Referer": "https://www.viaggiatreno.it/",
    },
    timeout=15,
)

print("HTTP:", response.status_code)
response.raise_for_status()

dati = response.json()

print(json.dumps(dati, indent=2, ensure_ascii=False))