"""Read Trujillo's three visible daily cards from the SENAMHI Observatorio."""
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

SOURCE = "https://observatorio.senamhi.gob.pe/"
LIMA = ZoneInfo("America/Lima")
OUTPUT = Path(__file__).resolve().parents[1] / "web" / "senamhi.json"
MONTHS = "ene feb mar abr may jun jul ago sep oct nov dic".split()


def temperature(text):
    value = text.strip().replace("−", "-")
    if not re.fullmatch(r"-?\d{1,2}(?:[.,]\d+)?\s*°(?:\s*C)?", value):
        raise ValueError("Temperatura desconocida")
    return float(value.split("°")[0].replace(",", "."))


def parse(cards, consulted):
    if len(cards) != 3:
        raise ValueError("Se esperaban tres días")
    days = []
    for offset, card in enumerate(cards):
        day = consulted.astimezone(LIMA).date() + timedelta(days=offset)
        label = card["date"].strip().lower().replace("set", "sep")
        if not re.fullmatch(rf"0?{day.day}\s+{MONTHS[day.month-1]}\.?", label):
            raise ValueError("Fecha fuera del período esperado")
        if card["place"].upper() != "PRONÓSTICO PARA TRUJILLO":
            raise ValueError("Distrito distinto de Trujillo")
        high = temperature(card["high"])
        low = temperature(card["low"])
        if not -40 <= low <= high <= 55:
            raise ValueError("Temperaturas incoherentes")
        icon = re.fullmatch(r"(?:.*/)?icon(\d{3})\.png", card["icon"])
        if not icon:
            raise ValueError("Símbolo desconocido")
        days.append(dict(date=day.isoformat(), high=high, low=low, icon=icon[1]))
    return dict(source=SOURCE, district="Trujillo", region="La Libertad",
                checkedAt=consulted.isoformat(timespec="seconds"), days=days)


def read_cards(page):
    page.goto(SOURCE, wait_until="domcontentloaded", timeout=60000)
    box = page.get_by_role("combobox", name="Buscar distrito o coordenadas")
    box.click()
    box.fill("Trujillo")
    option = page.locator('[id^="district-option-"]').filter(
        has_text=re.compile(r"^\s*TRUJILLO\s*LA LIBERTAD", re.I))
    option.click()
    rows = page.locator('.strip__day:has(img[alt="Pronóstico para TRUJILLO"])')
    rows.nth(2).wait_for()
    return rows.evaluate_all("""items => items.map(item => ({
        date: item.querySelector('.strip__date').textContent,
        high: item.querySelector('.strip__max').textContent,
        low: item.querySelector('.strip__min').textContent,
        place: item.querySelector('img').alt,
        icon: item.querySelector('img').getAttribute('src')
    }))""")


def main():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as engine:
        browser = engine.chromium.launch(channel="chrome")
        page = browser.new_page(locale="es-PE", timezone_id="America/Lima")
        forecast = parse(read_cards(page), datetime.now(LIMA))
        browser.close()
    tmp = OUTPUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(forecast, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp.replace(OUTPUT)


if __name__ == "__main__":
    main()
