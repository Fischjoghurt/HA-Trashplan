# Abfuhrtermine AWB Landkreis Karlsruhe für Home Assistant

Holt die Abfuhrtermine von der [AWB-Seite](https://www.awb-landkreis-karlsruhe.de/2841344.html)
und stellt sie als Kalender und Sensor bereit. Benötigt Home Assistant 2025.8 oder neuer.

## Installation

1. Den Ordner `custom_components/awb_karlsruhe` nach `config/custom_components/` von
   Home Assistant kopieren.
2. Home Assistant neu starten.
3. **Einstellungen → Geräte & Dienste → Integration hinzufügen** und nach
   „AWB Landkreis Karlsruhe“ suchen.

## Einrichtung

1. Ort, Straße und Hausnummer wählen.
2. Abfalltypen wählen, die in den Kalender sollen.
3. Je Abfalltyp angeben, jeder wievielte Termin zählt (1 = jeder, 2 = jeder zweite …).
4. Bei „jeder zweite“ oder mehr: den Termin wählen, mit dem die Zählung beginnt.

Die Schritte 2 bis 4 lassen sich später über das Zahnrad der Integration ändern. Für
mehrere Adressen die Integration mehrfach hinzufügen.

## Sensor

Der Zustand lautet zum Beispiel `Restabfall in 4 Tagen`, `Restabfall morgen` oder
`Restabfall heute`. Mehrere Abholungen am selben Tag werden zusammengefasst:
`Bio & Restabfall morgen`.

| Attribut | Beispiel | Bedeutung |
| --- | --- | --- |
| `tage` | `4` | Tage bis zur nächsten Abholung |
| `naechster_termin` | `2027-01-08` | Datum der nächsten Abholung |
| `typ` | `Bio & Restabfall` | Abfalltypen als Text |
| `typen` | `["Bio", "Restabfall"]` | Abfalltypen als Liste |
| `termine_je_typ` | `{"Bio": "2027-01-08"}` | Nächster Termin je Abfalltyp |

Kalender und Sensor berücksichtigen nur die gewählten Abfalltypen und Rhythmen.

## Gut zu wissen

- Die Termine werden alle 12 Stunden abgerufen. Verschiebungen durch Feiertage werden
  übernommen, ohne dass der Rhythmus „jeder zweite Termin“ kippt.
- Der AWB-Server sendet ein falsches Zwischenzertifikat. Das richtige von GlobalSign
  (gültig bis Juni 2029) liegt deshalb bei, die Zertifikatsprüfung bleibt aktiv.

## Tests

```bash
pip install -r requirements_test.txt
pytest
```
