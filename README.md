# ArbAI — Strážny pes (Fáza 1)

Lokálny watch-dog asistent a dashboard pre druhý monitor nad **Arbvantage**, postavený na deterministickej matematike z [Arbvantage Academy GitBooku](docs/arbvantage-gitbook.md).

## Pripojenie Arbvantage účtu (jednorazovo)

1. Spusti `inspect.bat` (alebo `.\.venv\Scripts\python.exe scripts\inspect_arbvantage.py`).
2. V otvorenom okne prehliadača sa prihlás do svojho Arbvantage účtu, otvor obrazovku s obchodným účtom a v termináli stlač `ENTER`.
3. Prihlasovacia session sa uloží lokálne do `data/browser_profile/`.

## Spustenie Strážneho psa

1. Dvakrát klikni na `start.bat` (automaticky reštartuje prípadný starý server na porte `8765` a otvorí dashboard).
2. Dashboard beží na `http://127.0.0.1:8765` so 5-minútovým cyklom kontroly a sledovaním **TOP 3** roll príležitostí.

## Testy

```powershell
.\.venv\Scripts\pytest.exe -v tests
```
