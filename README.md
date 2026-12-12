# TV Italia M3U (Autoaggiornata)

Playlist M3U in formato standard (`#EXTINF:-1 tvg-chno="..."`) compatibile con **TiviMate**, **VLC** e **Kodi**, ordinata secondo la numerazione LCN del Digitale Terrestre italiano e aggiornata automaticamente ogni 6 ore tramite GitHub Actions.

## Link da inserire in TiviMate / VLC

```text
https://raw.githubusercontent.com/Dedalo-Studio/tv-italia-m3u/main/list.m3u
```

Versione minimale (solo numerazione LCN e nome canale, per player semplici):

```text
https://raw.githubusercontent.com/Dedalo-Studio/tv-italia-m3u/main/simple.m3u
```

Ad ogni aggiornamento il convertitore (`update_m3u.py`) stampa quanti canali
sono stati letti, scritti e scartati (con il motivo), valida la playlist
(`validate_m3u.py`: header, `#EXTINF`, `tvg-id` univoci, URL, UTF-8/LF senza BOM)
e blocca la pubblicazione se la validazione fallisce. Test offline:
`python -m unittest discover -s . -p "test_*.py" -v`.

## Guida TV (EPG)

```text
https://tvit.leicaflorianrobert.dev/epg/list.xml
```
