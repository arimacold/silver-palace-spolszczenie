# Kod źródłowy instalatora

To pełny kod programu `SilverPalace-Spolszczenie.exe`. Możesz go przeczytać, sprawdzić i uruchomić samodzielnie.

## Co robi instalator
- Znajduje grę na dysku i sprawdza jej wersję.
- Pobiera spolszczenie z folderu `files/` w tym repozytorium i sprawdza sumę SHA-256 każdego pliku.
- Dodaje do gry **tylko dwa pliki** w folderze `Mods\SpLocalContent`. Nie zmienia żadnego pliku gry.
- Prosi Windows o zgodę administratora tylko na zapis, gdy gra leży w `Program Files`.
- Przycisk **Odinstaluj spolszczenie** usuwa te pliki.

## Czego nie robi
- Nie ingeruje w działającą grę ani w jej pamięć i nie obchodzi antycheata.
- Nie prosi o login ani hasło do gry.

Gra używa zabezpieczenia AntiCheatExpert, a modyfikowanie jej może łamać regulamin. Jawny kod pozwala sprawdzić, co robi
instalator, ale nie jest gwarancją braku kary. Instalujesz na własną odpowiedzialność.

## Gdzie szukać
- `sppl/core.py` – adresy, znajdowanie gry, lista dozwolonych plików
- `sppl/operations.py` – pobieranie, sprawdzanie, instalacja i usuwanie
- `sppl/elevate.py` – zapis za zgodą Windows
- `sppl/app.py`, `widgets.py`, `scene.py`, `city.py`, `hero.py`, `anim.py` – okno i grafika

## Uruchomienie i budowanie
Potrzebny jest Windows 10/11 i Python 3.10–3.12.
- `run_dev.bat` – uruchamia instalator prosto z kodu
- `build.bat` – buduje plik EXE i ZIP
- `python -m pytest tests` – testy (wymaga `pytest`)

## Licencja
MIT, treść w pliku `LICENSE`. Obejmuje kod w tym folderze, a nie samo tłumaczenie ani teksty gry.

## Suma kontrolna wydania v1.0.1
SHA-256 pliku `SilverPalace-Spolszczenie.zip`:

`08929db91b80af7254de20a06bdc2b5e2387b47d6214193db0f5ee71bd965b46`

W PowerShellu sprawdzisz ją poleceniem `Get-FileHash SilverPalace-Spolszczenie.zip`. EXE zbudowany samodzielnie będzie miał
inną sumę, to normalne.
