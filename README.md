# Kindle-Wetter

Erzeugt ein Wetterbild (600 × 800 Pixel, Graustufen) für einen Kindle 4.
GitHub Actions legt das aktuelle Bild im Branch `bild` als `wetter.png` ab.

Lokal ausprobieren:

    pip install -r requirements.txt
    python wetter.py wetter.png

Ort und Koordinaten stehen oben in `wetter.py`, die Zeiten in
`.github/workflows/wetter.yml`.

Wetterdaten: [Open-Meteo.com](https://open-meteo.com) (CC BY 4.0).
Pollendaten: CAMS (Copernicus) über Open-Meteo, Stufen nach MeteoSchweiz. Die
Pollenzeile erscheint nur, wenn an dem Tag Pollen in der Luft sind.
Wetterwarnungen: [GeoSphere Austria](https://warnungen.zamg.at) (ohne Hitze und
Kälte), sichtbar, wenn sie gelten oder in den nächsten 24 Stunden beginnen.
Schrift: Liberation Sans (SIL Open Font License, siehe `schrift/LICENSE`).
