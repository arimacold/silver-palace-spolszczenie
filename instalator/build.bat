@echo off
rem ============================================================================
rem  Build instalatora Silver Palace: Nuitka w trybie "standalone" (folder, BEZ onefile, BEZ UPX).
rem  Tak samo jak instalator AION 2, ktory nie jest wykrywany przez antywirusy.
rem  Wymagania: Windows 10/11, Python 3.10-3.12 z python.org (zaznacz "Add python.exe to PATH"),
rem  internet przy pierwszym uruchomieniu (Nuitka sama pobierze kompilator, jesli go nie masz).
rem  Wynik: build\SilverPalace-Spolszczenie\  oraz  SilverPalace-Spolszczenie.zip
rem  Numer wersji jest w jednym miejscu: sppl\__init__.py (trafia do okna, pliku EXE i wersja.txt w ZIP-ie).
rem  Kompiluje na polowie rdzeni, zeby komputer dalo sie normalnie uzywac (inna liczba: set RDZENIE=4 przed build.bat).
rem ============================================================================
setlocal
cd /d "%~dp0"

if not exist .venv-build\Scripts\python.exe python -m venv .venv-build || goto :error
call .venv-build\Scripts\activate.bat || goto :error
python -c "import nuitka, PySide6, requests" >nul 2>nul || python -m pip install -r requirements.txt nuitka || goto :error

set WERSJA=
for /f "delims=" %%v in ('python -c "from sppl import __version__ as v; print(v)"') do set WERSJA=%%v
if "%WERSJA%"=="" goto :error
if not defined RDZENIE set /a RDZENIE=%NUMBER_OF_PROCESSORS%/2
if %RDZENIE% LSS 1 set RDZENIE=1
echo Buduje instalator %WERSJA% (rdzenie: %RDZENIE%)...

if exist build rmdir /s /q build
if exist SilverPalace-Spolszczenie.zip del /q SilverPalace-Spolszczenie.zip

python -m nuitka ^
  --standalone ^
  --assume-yes-for-downloads ^
  --jobs=%RDZENIE% ^
  --enable-plugin=pyside6 ^
  --windows-console-mode=disable ^
  --windows-icon-from-ico=assets\ikona.ico ^
  --company-name="Arima" ^
  --product-name="Silver Palace - Instalator spolszczenia" ^
  --file-description="Instalator polskiego tlumaczenia Silver Palace" ^
  --copyright="Arima - fanowskie tlumaczenie" ^
  --file-version=%WERSJA%.0 ^
  --product-version=%WERSJA%.0 ^
  --include-package=sppl ^
  --nofollow-import-to=pytest,tkinter,unittest,PIL ^
  --output-dir=build ^
  --output-filename=SilverPalace-Spolszczenie.exe ^
  main.py || goto :error

ren build\main.dist SilverPalace-Spolszczenie || goto :error
>build\SilverPalace-Spolszczenie\wersja.txt echo %WERSJA%
powershell -NoProfile -Command "Compress-Archive -Path 'build\SilverPalace-Spolszczenie' -DestinationPath 'SilverPalace-Spolszczenie.zip' -Force" || goto :error
powershell -NoProfile -Command "Get-FileHash 'SilverPalace-Spolszczenie.zip' -Algorithm SHA256 | Format-List"

echo.
echo Gotowe: SilverPalace-Spolszczenie.zip, wersja %WERSJA% (rozpakuj i uruchom SilverPalace-Spolszczenie\SilverPalace-Spolszczenie.exe)
echo Wrzuc ZIP do GitHub Releases - w tlumaczu: Wydanie -^> Wyslij instalator. Nie uzywaj UPX ani onefile.
exit /b 0

:error
echo.
echo BLAD budowania. Sprawdz komunikaty powyzej.
exit /b 1
