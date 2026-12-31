#!/usr/bin/env python3
"""Erzeugt ein Wetterbild (600x800, Graustufen-PNG) für den Kindle 4.

Aufruf: python3 wetter.py [ausgabe.png] [--daten wetter.json]
"""
import argparse
import datetime as dt
import json
import math
import os
import time
import urllib.parse
import urllib.request
import zoneinfo

from PIL import Image, ImageDraw, ImageFont

# ---- Einstellungen ----
ORT = "Wien 15"
BREITE, LAENGE = 48.196, 16.335  # Gegend um das Amtshaus für den 15. Bezirk
ZEITZONE = "Europe/Vienna"

W, H = 600, 800
RAND = 28
SCHWARZ, DUNKEL, GRAU, WEISS = 0, 70, 110, 255

# Liberation Sans, freie Schrift (SIL Open Font License, siehe schrift/LICENSE)
ORDNER = os.path.dirname(os.path.abspath(__file__))
SCHRIFTEN = {False: "LiberationSans-Regular.ttf", True: "LiberationSans-Bold.ttf"}

# Die Fußzeile bleibt links frei, dort blendet der Kindle den Akkustand ein:
#   eips -g 0 768 akku/<Prozent>.png
# eips ignoriert auf dem Kindle 4 die x-Koordinate, der Rand steckt daher im Bild.
AKKU_GROESSE = (RAND + 104, 26)

TAGE = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
MONATE = ["Jänner", "Februar", "März", "April", "Mai", "Juni", "Juli",
          "August", "September", "Oktober", "November", "Dezember"]

# Pollen: Anzeigename -> (Feld bei Open-Meteo, Untergrenzen der Stufen).
# Tagesmittel in Pollen/m³, Belastungsklassen nach MeteoSchweiz (Stand 2024).
# Unter der ersten Grenze erscheint nichts.
POLLEN = {
    "Birke": ("birch_pollen", (1, 11, 70, 300)),
    "Gräser": ("grass_pollen", (1, 20, 50, 150)),
}
STUFEN = ["schwach", "mäßig", "stark", "sehr stark"]

# Amtliche Warnungen von GeoSphere Austria: Typ -> Name. Hitze (6) und Kälte (7)
# fehlen absichtlich. Angezeigt wird, was gerade gilt oder in den nächsten
# WARN_STUNDEN beginnt.
WARNUNGEN = {1: "Sturm", 2: "Regen", 3: "Schnee", 4: "Glatteis", 5: "Gewitter"}
WARNFARBEN = {1: "gelb", 2: "orange", 3: "rot"}
WARN_STUNDEN = 24

# Bis zu diesem (gerundeten) UV-Index bleibt er in der 4-Tage-Übersicht weg
UV_EGAL = 2

# WMO-Code -> (Text, Symbol)
CODES = {
    0: ("Klar", "klar"), 1: ("Überwiegend klar", "heiter"),
    2: ("Teils bewölkt", "heiter"), 3: ("Bedeckt", "wolke"),
    45: ("Nebel", "nebel"), 48: ("Reifnebel", "nebel"),
    51: ("Leichter Niesel", "niesel"), 53: ("Nieselregen", "niesel"),
    55: ("Starker Niesel", "regen"), 56: ("Gefrierender Niesel", "eisregen"),
    57: ("Gefrierender Niesel", "eisregen"), 61: ("Leichter Regen", "niesel"),
    63: ("Regen", "regen"), 65: ("Starker Regen", "regen"),
    66: ("Eisregen", "eisregen"), 67: ("Starker Eisregen", "eisregen"),
    71: ("Leichter Schnee", "schnee"), 73: ("Schneefall", "schnee"),
    75: ("Starker Schnee", "schnee"), 77: ("Schneegriesel", "schnee"),
    80: ("Leichte Schauer", "niesel"), 81: ("Regenschauer", "regen"),
    82: ("Starke Schauer", "regen"), 85: ("Schneeschauer", "schnee"),
    86: ("Starke Schneeschauer", "schnee"), 95: ("Gewitter", "gewitter"),
    96: ("Gewitter mit Hagel", "gewitter"), 99: ("Gewitter mit Hagel", "gewitter"),
}


def lade_daten():
    q = {
        "latitude": BREITE, "longitude": LAENGE, "timezone": ZEITZONE, "forecast_days": 5,
        "current": "temperature_2m,apparent_temperature,weather_code,"
                   "wind_speed_10m,wind_direction_10m,is_day",
        "hourly": "temperature_2m,precipitation_probability,weather_code,is_day",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
                 "precipitation_probability_max,precipitation_sum,uv_index_max,sunrise,sunset",
    }
    daten = hole("https://api.open-meteo.com/v1/forecast", q, 4)
    q = {
        "latitude": BREITE, "longitude": LAENGE, "timezone": ZEITZONE, "forecast_days": 1,
        "hourly": ",".join(feld for feld, _ in POLLEN.values()),
    }
    try:
        daten["pollen"] = hole("https://air-quality-api.open-meteo.com/v1/air-quality", q, 2)["hourly"]
    except (OSError, ValueError, KeyError) as e:
        print("Pollendaten nicht verfügbar:", e)  # das Wetterbild entsteht trotzdem
        daten["pollen"] = None
    try:
        antwort = hole("https://warnungen.zamg.at/wsapp/api/getWarningsForCoords",
                       {"lon": LAENGE, "lat": BREITE, "lang": "de"}, 2)
        daten["warnungen"] = [w["properties"]["rawinfo"]
                              for w in antwort["properties"]["warnings"]]
    except (OSError, ValueError, KeyError, TypeError) as e:
        print("Warnungen nicht verfügbar:", e)
        daten["warnungen"] = None
    return daten


def hole(url, parameter, versuche):
    for versuch in range(1, versuche + 1):
        try:
            with urllib.request.urlopen(url + "?" + urllib.parse.urlencode(parameter),
                                        timeout=30) as r:
                return json.load(r)
        except OSError:
            if versuch == versuche:
                raise
            time.sleep(15 * versuch)


def pollenteile(pollen):
    """Teile der Pollenzeile als (Text, Warnung ab "stark"), leer wenn nichts fliegt."""
    teile, fehlt = [], False
    for name, (feld, grenzen) in POLLEN.items():
        werte = [w for w in (pollen or {}).get(feld, []) if w is not None]
        if not werte:
            fehlt = True
            continue
        mittel = round(sum(werte) / len(werte))
        stufe = sum(mittel >= g for g in grenzen)
        if stufe:
            teile.append((f"{name} {STUFEN[stufe - 1]}", stufe >= 3))
    if not teile and fehlt:
        return [("keine Daten", False)]
    return teile


def zeitraum(start, ende, jetzt):
    """Z. B. "Fr 8–18 Uhr", "Do 22 – Fr 6" oder, wenn schon gültig, "bis 18 Uhr"."""
    def uhr(t):
        return f"{t.hour}:{t.minute:02}" if t.minute else str(t.hour)

    def tag(t):
        return TAGE[t.weekday()]

    if ende.hour == ende.minute == 0:  # Mitternacht gehört noch zum Vortag
        ende -= dt.timedelta(days=1)
        ende_uhr = "24"
    else:
        ende_uhr = uhr(ende)
    if start <= jetzt:
        return f"bis {'' if ende.date() == jetzt.date() else tag(ende) + ' '}{ende_uhr} Uhr"
    if start.date() == ende.date():
        return f"{tag(start)} {uhr(start)}–{ende_uhr} Uhr"
    return f"{tag(start)} {uhr(start)} – {tag(ende)} {ende_uhr}"


def warnzeilen(warnungen, jetzt, platz):
    """Höchstens `platz` Zeilen, jeweils als Liste von (Text, Warndreieck)."""
    if warnungen is None:
        return [[("Wetterwarnungen: keine Daten", False)]]
    zone = zoneinfo.ZoneInfo(ZEITZONE)
    jetzt = jetzt.replace(tzinfo=zone)
    je_typ = {}
    for w in warnungen:
        typ, stufe = int(w["wtype"]), int(w["wlevel"])
        start, ende = (dt.datetime.fromtimestamp(int(w[k]), zone) for k in ("start", "end"))
        if (typ not in WARNUNGEN or stufe not in WARNFARBEN or ende <= jetzt
                or start > jetzt + dt.timedelta(hours=WARN_STUNDEN)):
            continue
        # je Art nur die stärkste, bei gleicher Stufe die früheste
        if typ not in je_typ or (-stufe, start) < je_typ[typ][:2]:
            je_typ[typ] = (-stufe, start, ende, typ)
    liste = sorted(je_typ.values())
    if len(liste) <= platz:
        return [[(f"{WARNUNGEN[typ]}warnung {WARNFARBEN[-s]}, {zeitraum(start, ende, jetzt)}", True)]
                for s, start, ende, typ in liste]
    teile = [f"{WARNUNGEN[typ]} {WARNFARBEN[-s]}" for s, _, _, typ in liste]
    if len(teile) > 2:  # mehr passt nicht in die Zeile
        teile[2:] = [f"+{len(teile) - 2}"]
    return [[("Warnung: " + ", ".join(teile), True)]]


def warndreieck(bild, x, y, h):
    """Dreieck mit Rufzeichen, linke untere Ecke auf (x, y); gibt die Breite zurück."""
    k = 8
    b = round(h * 1.12)
    im = Image.new("L", (b * k, h * k), WEISS)
    d = ImageDraw.Draw(im)
    n, m = h * k, b * k / 2
    d.polygon([(m, 0), (b * k - 1, n - 1), (0, n - 1)], fill=SCHWARZ)
    s = n * 0.065  # halbe Strichbreite des Rufzeichens
    d.polygon([(m - s * 1.15, n * 0.34), (m + s * 1.15, n * 0.34),
               (m + s * 0.8, n * 0.70), (m - s * 0.8, n * 0.70)], fill=WEISS)
    d.ellipse([m - s * 1.1, n * 0.77, m + s * 1.1, n * 0.77 + s * 2.2], fill=WEISS)
    bild.paste(im.resize((b, h), Image.LANCZOS), (round(x), round(y - h)))
    return b


def schrift(groesse, fett=False):
    return ImageFont.truetype(os.path.join(ORDNER, "schrift", SCHRIFTEN[fett]), groesse)


def grad(wert):
    return f"{round(wert)}°".replace("-", "−")


def prozent(wert):
    return "–" if wert is None else f"{round(wert)} %"


def menge(wert):
    if wert is None:
        return "– mm"
    if wert < 0.05:
        return "0 mm"
    return (f"{wert:.1f}" if wert < 9.95 else f"{round(wert)}").replace(".", ",") + " mm"


def uv(wert):
    return "–" if wert is None else str(round(wert))


def akkubild(stand):
    """Kleines Akkusymbol mit Prozentwert; der Kindle blendet es selbst ein."""
    im = Image.new("L", AKKU_GROESSE, WEISS)
    d = ImageDraw.Draw(im)
    d.rectangle([RAND, 5, RAND + 33, 20], outline=SCHWARZ, width=2)
    d.rectangle([RAND + 34, 9, RAND + 36, 16], fill=SCHWARZ)
    breite = round(27 * stand / 100)
    if breite:
        d.rectangle([RAND + 3, 8, RAND + 3 + breite, 17], fill=SCHWARZ)
    d.text((RAND + 44, 20), f"{stand} %", font=schrift(19, True), fill=SCHWARZ, anchor="ls")
    return im


def symbol(bild, cx, cy, g, code, nacht=False):
    """Zeichnet ein Wettersymbol, zentriert auf (cx, cy), Kantenlänge g."""
    k = 4
    n = g * k
    art = CODES.get(code, ("", "wolke"))[1]
    im = Image.new("L", (n, n), WEISS)
    d = ImageDraw.Draw(im)
    s = max(k * 2, round(n * 0.035))  # Strichstärke

    def kreis(x, y, r, f):
        d.ellipse([n * (x - r), n * (y - r), n * (x + r), n * (y + r)], fill=f)

    def linie(x1, y1, x2, y2, f=SCHWARZ, b=s):
        d.line([n * x1, n * y1, n * x2, n * y2], fill=f, width=b)
        for x, y in ((x1, y1), (x2, y2)):
            d.ellipse([n * x - b / 2, n * y - b / 2, n * x + b / 2, n * y + b / 2], fill=f)

    def gestirn(x, y, r):
        if nacht:
            kreis(x, y, r * 1.25, SCHWARZ)
            kreis(x + r * 0.6, y - r * 0.4, r * 1.05, WEISS)
            return
        for i in range(8):
            a = i * math.pi / 4
            linie(x + math.cos(a) * r * 1.45, y + math.sin(a) * r * 1.45,
                  x + math.cos(a) * r * 1.95, y + math.sin(a) * r * 1.95)
        kreis(x, y, r, SCHWARZ)
        kreis(x, y, r - s / n, WEISS)

    def wolke(dy=0.0, f=WEISS):
        teile = [(0.30, 0.56, 0.15), (0.48, 0.43, 0.20), (0.70, 0.54, 0.17)]
        for rand, farbe in ((s / n, SCHWARZ), (0, f)):
            for x, y, r in teile:
                kreis(x, y + dy, r + rand, farbe)
            d.rounded_rectangle([n * (0.15 - rand), n * (0.56 + dy),
                                 n * (0.87 + rand), n * (0.71 + dy + rand)],
                                radius=n * (0.10 + rand), fill=farbe,
                                corners=(False, False, True, True))

    if art == "klar":
        gestirn(0.5, 0.5, 0.21)
    elif art == "heiter":
        gestirn(*((0.74, 0.25, 0.15) if nacht else (0.66, 0.33, 0.14)))
        wolke(0.10)
    elif art == "wolke":
        wolke(0.02, 215)
    elif art == "nebel":
        wolke(-0.14)
        for i, (a, b) in enumerate(((0.16, 0.84), (0.26, 0.92), (0.12, 0.74))):
            linie(a, 0.70 + i * 0.10, b, 0.70 + i * 0.10, DUNKEL)
    else:
        wolke(-0.14, 215)
        if art in ("niesel", "regen", "eisregen"):
            xs = (0.36, 0.62) if art == "niesel" else (0.28, 0.48, 0.68)
            for i, x in enumerate(xs):
                if art == "eisregen" and i == 1:
                    kreis(x, 0.80, 0.045, SCHWARZ)
                else:
                    linie(x + 0.04, 0.70, x - 0.03, 0.88)
        elif art == "schnee":
            for x, y in ((0.30, 0.76), (0.50, 0.84), (0.70, 0.76)):
                for i in range(3):
                    a = i * math.pi / 3 + math.pi / 6
                    dx, dy = math.cos(a) * 0.065, math.sin(a) * 0.065
                    linie(x - dx, y - dy, x + dx, y + dy, b=max(k, round(s * 0.7)))
        elif art == "gewitter":
            d.polygon([(n * x, n * y) for x, y in
                       ((0.54, 0.60), (0.36, 0.80), (0.48, 0.80), (0.42, 0.97),
                        (0.64, 0.74), (0.52, 0.74), (0.60, 0.60))], fill=SCHWARZ)
    im = im.resize((g, g), Image.LANCZOS)
    bild.paste(im, (round(cx - g / 2), round(cy - g / 2)))


def zeichne(daten):
    akt, std, tag = daten["current"], daten["hourly"], daten["daily"]
    jetzt = dt.datetime.fromisoformat(akt["time"])
    bild = Image.new("L", (W, H), WEISS)
    d = ImageDraw.Draw(bild)

    def text(x, y, t, g, fett=False, f=SCHWARZ, anker="ms"):
        d.text((x, y), t, font=schrift(g, fett), fill=f, anchor=anker)

    def trenner(y):
        d.line([RAND, y, W - RAND, y], fill=SCHWARZ, width=2)

    def tropfen(x, y, t, g):
        """Text mit Regentropfen davor, gemeinsam zentriert auf x."""
        b = d.textlength(t, font=schrift(g))
        r = g * 0.24
        links = x - (b + 2 * r + 6) / 2
        mx, my = links + r, y - r
        d.ellipse([mx - r, my - r, mx + r, my + r], fill=SCHWARZ)
        d.polygon([(mx, y - g * 0.86), (mx - r * 0.92, my - r * 0.35),
                   (mx + r * 0.92, my - r * 0.35)], fill=SCHWARZ)
        text(links + 2 * r + 6, y, t, g, anker="ls")

    # Kopf
    text(RAND, 48, ORT, 36, True, anker="ls")
    text(W - RAND, 48, f"{TAGE[jetzt.weekday()]}, {jetzt.day}. {MONATE[jetzt.month - 1]}", 28,
         anker="rs")
    trenner(64)

    # Warnungen und Pollen, nur wenn relevant (höchstens zwei Zeilen);
    # der Block darunter rückt dann etwas zusammen
    pollen = pollenteile(daten.get("pollen"))
    warnungen = warnzeilen(daten.get("warnungen"), jetzt, 1 if pollen else 2)
    zeilen = list(warnungen)
    if pollen:
        zeilen.append([("Pollen:", False)]
                      + [(t + ("," if n < len(pollen) else ""), w)
                         for n, (t, w) in enumerate(pollen, 1)])
    for n, zeile in enumerate(zeilen):
        x, y = RAND, 92 + 29 * n
        for t, warnung in zeile:
            if warnung:
                x += warndreieck(bild, x, y + 1, 21) + 5
            text(x, y, t, 23, True, anker="ls")
            x += d.textlength(t + " ", font=schrift(23, True))

    # Aktuell: Symbol (Mitte, Größe), Temperatur (y, Größe), Text, gefühlt
    cy, g, y, gt, yt, yg = [(166, 190, 188, 130, 234, 266),
                            (180, 164, 200, 118, 240, 270),
                            (203, 140, 213, 98, 245, 272)][len(zeilen)]
    symbol(bild, 156, cy, g, akt["weather_code"], not akt["is_day"])
    text(420, y, grad(akt["temperature_2m"]), gt, True)
    text(420, yt, CODES.get(akt["weather_code"], ("Unbekannt", ""))[0], 28, True)
    text(420, yg, f"gefühlt {grad(akt['apparent_temperature'])}", 25)

    # Kennzahlen für heute
    ab = next((i for i, t in enumerate(std["time"])
               if dt.datetime.fromisoformat(t) > jetzt), 0)
    richtung = ["N", "NO", "O", "SO", "S", "SW", "W", "NW"][
        round(akt["wind_direction_10m"] / 45) % 8]
    werte = [
        ("Max / Min", f"{grad(tag['temperature_2m_max'][0])} / {grad(tag['temperature_2m_min'][0])}"),
        ("Regen", menge(tag["precipitation_sum"][0])),
        (f"Wind {richtung}", f"{round(akt['wind_speed_10m'])} km/h"),
        ("UV", uv(tag["uv_index_max"][0])),
        ("Sonne", f"{tag['sunrise'][0][11:]}–{tag['sunset'][0][11:]}"),
    ]
    trenner(284)
    for x, (name, wert) in zip((78, 188, 298, 384, 498), werte):
        text(x, 312, name, 21)
        text(x, 342, wert, 24, True)
    trenner(358)

    # Nächste Stunden, alle 2 Stunden
    breite = (W - 2 * RAND) / 6
    for n in range(6):
        i = ab + n * 2
        x = RAND + breite * (n + 0.5)
        text(x, 387, f"{std['time'][i][11:13]} Uhr", 22)
        symbol(bild, x, 422, 60, std["weather_code"][i], not std["is_day"][i])
        text(x, 478, grad(std["temperature_2m"][i]), 28, True)
        tropfen(x, 506, prozent(std["precipitation_probability"][i]), 22)
    trenner(522)

    # Nächste Tage
    breite = (W - 2 * RAND) / 4
    for n in range(1, 5):
        x = RAND + breite * (n - 0.5)
        if n > 1:
            xl = RAND + breite * (n - 1)
            d.line([xl, 536, xl, 752], fill=GRAU, width=1)
        text(x, 554, TAGE[dt.date.fromisoformat(tag["time"][n]).weekday()], 27, True)
        symbol(bild, x, 602, 84, tag["weather_code"][n])
        text(x, 670, f"{grad(tag['temperature_2m_max'][n])} / {grad(tag['temperature_2m_min'][n])}",
             27, True)
        tropfen(x, 698, prozent(tag["precipitation_probability_max"][n]), 22)
        text(x, 725, menge(tag["precipitation_sum"][n]), 22)
        uv_tag = tag["uv_index_max"][n]
        if uv_tag is None or round(uv_tag) > UV_EGAL:
            text(x, 752, f"UV {uv(uv_tag)}", 22)

    text(248, 788, f"Stand {jetzt:%H:%M} Uhr", 19)
    quelle = "Open-Meteo, GeoSphere" if warnungen else "Daten: Open-Meteo.com"
    text(W - RAND, 788, quelle, 19, anker="rs")
    return bild


def main():
    p = argparse.ArgumentParser()
    p.add_argument("ausgabe", nargs="?", default="wetter.png")
    p.add_argument("--daten", help="gespeicherte JSON-Datei statt Abruf")
    p.add_argument("--akkubilder", metavar="ORDNER", help="Akkusymbole 0-100 erzeugen")
    a = p.parse_args()
    if a.akkubilder:
        os.makedirs(a.akkubilder, exist_ok=True)
        for stand in range(101):
            akkubild(stand).save(os.path.join(a.akkubilder, f"{stand}.png"), optimize=True)
        return
    if a.daten:
        with open(a.daten, encoding="utf-8") as f:
            daten = json.load(f)
    else:
        daten = lade_daten()
    zeichne(daten).save(a.ausgabe, optimize=True)


if __name__ == "__main__":
    main()
