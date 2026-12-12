#!/usr/bin/env python3
"""Scarica la lista TV italiana LCN e la converte in formato M3U standard per TiviMate."""

import re
import urllib.request
from pathlib import Path

SOURCE_URL = "https://tvit.leicaflorianrobert.dev/iptv/list.m3u"
BASE_DIR = Path(__file__).resolve().parent
OUTPUT_FILE = BASE_DIR / "list.m3u"
SIMPLE_FILE = BASE_DIR / "simple.m3u"


def main() -> None:
    req = urllib.request.Request(SOURCE_URL, headers={"User-Agent": "Mozilla/5.0"})
    raw = urllib.request.urlopen(req, timeout=20).read().decode("utf-8")
    out: list[str] = []
    simple: list[str] = ["#EXTM3U"]
    count = 0

    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        match = re.match(r"^#EXTINF:(\d+)\s+(.*)$", line)
        if match:
            chno, rest = match.group(1), match.group(2)
            rest = re.sub(r'\s+(?:tvg-shift|radio)=""', "", rest)
            rest = re.sub(r",\s+", ",", rest, count=1)
            if "tvg-chno=" not in rest:
                out.append(f'#EXTINF:-1 tvg-chno="{chno}" {rest}')
            else:
                out.append(f"#EXTINF:-1 {rest}")
            name = rest.split(",", 1)[1].strip() if "," in rest else f"Canale {chno}"
            simple.append(f'#EXTINF:-1 tvg-chno="{chno}",{name}')
            count += 1
        else:
            out.append(line)
            if line.startswith("http"):
                simple.append(line)

    if count == 0:
        raise RuntimeError("Nessun canale trovato nella lista sorgente; annullo l'aggiornamento.")

    OUTPUT_FILE.write_text("\n".join(out) + "\n", encoding="utf-8")
    SIMPLE_FILE.write_text("\n".join(simple) + "\n", encoding="utf-8")
    print(f"OK: salvati {count} canali in {OUTPUT_FILE.name} e {SIMPLE_FILE.name}")


if __name__ == "__main__":
    main()
