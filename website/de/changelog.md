# Änderungen

Jede Version wird automatisch als [GitHub-Release](https://github.com/PXLJAKE/Dusk-Dawn/releases) veröffentlicht, HACS bietet sie dann als Update an. Die vollständigen Release-Notes mit allen Pull Requests stehen dort. Hier eine Zusammenfassung.

## 0.3.13

- Schlafplätze lassen sich Home-Assistant-Benutzern zuordnen: Jede Person sieht nur ihre eigenen und bekommt nur deren Wecker-Popup ([#35](https://github.com/PXLJAKE/Dusk-Dawn/pull/35)).

## 0.3.12

- Wenn der Wecker klingelt: Popup auf jeder Seite von Home Assistant, Benachrichtigung aufs Handy mit Tasten, Schlummern ([#34](https://github.com/PXLJAKE/Dusk-Dawn/pull/34)).

## 0.3.11

- `numpy` steht in den Abhängigkeiten. Der Rust-Klangkern wird bei jedem Release neu gebaut ([#33](https://github.com/PXLJAKE/Dusk-Dawn/pull/33)).

## 0.3.9

- Hochladen eigener Aufnahmen blockiert Home Assistant nicht mehr, zu große Uploads werden aufgeräumt ([#31](https://github.com/PXLJAKE/Dusk-Dawn/pull/31)).

## 0.3.8

- Weckton „Vogelchor“ entfernt. Es bleiben Glocken und Klassisch ([#30](https://github.com/PXLJAKE/Dusk-Dawn/pull/30)).

## 0.3.7

- Die Seitenleiste zeigt in der Browser-Konsole die echte Version ([#29](https://github.com/PXLJAKE/Dusk-Dawn/pull/29)).

## 0.3.6

- Szenen: eigene Szenen mit Licht und Farbverlauf, Sortieren per Drag and Drop, „Gute Nacht“ als bearbeitbarer Vorschlag ([#28](https://github.com/PXLJAKE/Dusk-Dawn/pull/28)).
- Soundlampe: kein Stottern mehr bei vielen Klängen ([#27](https://github.com/PXLJAKE/Dusk-Dawn/pull/27)).

## 0.3.5

- Klänge und Wecker deutlich leiser: Regler ganz oben −18 dB, Wecker zusätzlich −12 dB ([#26](https://github.com/PXLJAKE/Dusk-Dawn/pull/26)). Die Soundlampe braucht dafür ein Update ihrer Software.
- Doku: Integration und Soundlampe getrennt ([#25](https://github.com/PXLJAKE/Dusk-Dawn/pull/25)).

## 0.3.4

- Eigene Klänge unbegrenzt und benennbar. Die eingebauten Natur-Klänge (unter anderem Bach) sind entfernt ([#24](https://github.com/PXLJAKE/Dusk-Dawn/pull/24)).

## 0.3.3

- Leisere Klänge und Wecker, Präsenz-Start erst nach 10 Minuten, Automatik nur nach Zeitraum, ein ausgeschalteter Sleep-Timer bleibt aus ([#23](https://github.com/PXLJAKE/Dusk-Dawn/pull/23)).

## 0.3.2

- Soundlampe: Der Wecker läuft auf der Lampe selbst, auch ohne Home Assistant ([#22](https://github.com/PXLJAKE/Dusk-Dawn/pull/22)).

## 0.3.1

- Neues Logo ([#21](https://github.com/PXLJAKE/Dusk-Dawn/pull/21)).

## 0.3.0

- Eigene Aufnahmen hochladen, nahtlos abgespielt ([#19](https://github.com/PXLJAKE/Dusk-Dawn/pull/19)).
- Automatisches Release bei jedem Merge, damit HACS Updates anbietet ([#20](https://github.com/PXLJAKE/Dusk-Dawn/pull/20)).
- Soundlampe: optionaler EQ, korrigiertes Lautsprecher-Lochbild ([#17](https://github.com/PXLJAKE/Dusk-Dawn/pull/17), [#18](https://github.com/PXLJAKE/Dusk-Dawn/pull/18)).

## Vor 0.3.0

Vor Version 0.3.0 gab es keine versionierten Releases. Die Entwicklung davor steht in der [Commit-Historie](https://github.com/PXLJAKE/Dusk-Dawn/commits/main).
