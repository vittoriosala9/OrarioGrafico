import requests

BASE = (
    "https://www.viaggiatreno.it/"
    "infomobilita/resteasy/viaggiatreno"
)

numero = "10276"
url = f"{BASE}/cercaNumeroTreno/{numero}"

try:
    r = requests.get(
        url,
        headers={
            "User-Agent": "Mozilla/5.0",
            "Accept": "application/json, text/plain, */*",
            "Referer": "https://www.viaggiatreno.it/",
        },
        timeout=15,
    )

    print("HTTP:", r.status_code)
    print("URL:", r.url)
    print("Content-Type:", r.headers.get("Content-Type"))
    print("Risposta:", r.text[:2000])

    r.raise_for_status()
    print("JSON:", r.json())

except requests.RequestException as e:
    print("Errore HTTP:", e)
