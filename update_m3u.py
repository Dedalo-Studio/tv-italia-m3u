#!/usr/bin/env python3
"""Scarica la lista TV italiana LCN e la converte in M3U standard per TiviMate.

La conversione e' una pipeline esplicita e validata:

1. parsing riga per riga (stato: EXTINF pendente -> direttive -> URL),
2. pulizia di ogni canale (nome e gruppo sempre presenti, attributi vuoti
   rimossi, virgolette/caratteri di controllo sanificati, URL ripuliti),
3. deduplica sicura (duplicati esatti scartati; tvg-id in conflitto resi
   univoci, mai a scapito di stream diversi con lo stesso titolo),
4. validazione strutturale del risultato (validate_m3u) PRIMA di scrivere,
5. scrittura UTF-8 con soli LF, senza BOM.

Ogni run stampa le statistiche: canali in input, scritti e scartati con il
motivo esatto, cosi' un calo anomalo e' visibile subito nei log di GitHub
Actions invece di comparire come "canali mancanti" su TiviMate.
"""

import re
import urllib.request
from pathlib import Path

SOURCE_URL = "https://tvit.leicaflorianrobert.dev/iptv/list.m3u"
EPG_URL = "https://tvit.leicaflorianrobert.dev/epg/list.xml"
BASE_DIR = Path(__file__).resolve().parent
OUTPUT_FILE = BASE_DIR / "list.m3u"
SIMPLE_FILE = BASE_DIR / "simple.m3u"

# Gruppo usato quando un canale non ne ha uno valido (TiviMate raggruppa
# per group-title: un valore vuoto/malformato puo' nascondere il canale).
DEFAULT_GROUP = "Italia"

# Attributi che TiviMate gestisce male quando vuoti o che qui non servono.
DROP_ATTRS = {"tvg-shift", "radio"}

URL_SCHEME_RE = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.-]*)://")
CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
ATTR_RE = re.compile(r"""([A-Za-z0-9_-]+)\s*=\s*(?:"([^"]*)"|([^\s,]+))""")


def clean_text(value: str) -> str:
    """Rimuove caratteri di controllo, unifica gli spazi e taglia gli estremi."""
    value = CONTROL_CHARS_RE.sub(" ", value)
    return re.sub(r"\s+", " ", value).strip()


def clean_attr_value(value: str) -> str:
    """Valore attributo sicuro dentro virgolette M3U: niente virgolette doppie
    ne' caratteri di controllo (rompono il parsing di TiviMate)."""
    return clean_text(value).replace('"', "'")


def split_extinf(rest: str) -> tuple[dict[str, str], str]:
    """Divide la parte dopo `#EXTINF:<durata>` in (attributi, nome).

    La virgola separatrice e' la prima virgola FUORI dalle virgolette:
    un `tvg-name="Radio, Sport"` non deve troncare il parsing.
    """
    in_quotes = False
    split_at = None
    for i, ch in enumerate(rest):
        if ch == '"':
            in_quotes = not in_quotes
        elif ch == "," and not in_quotes:
            split_at = i
            break
    if split_at is None:
        attrs_part, name = rest, ""
    else:
        attrs_part, name = rest[:split_at], rest[split_at + 1:]
    attrs: dict[str, str] = {}
    for match in ATTR_RE.finditer(attrs_part):
        key = match.group(1).lower()
        value = match.group(2) if match.group(2) is not None else (match.group(3) or "")
        if key not in attrs:  # primo valore vince; duplicati nella sorgente scartati
            attrs[key] = value
    return attrs, name


def slugify(text: str) -> str:
    """Slug ASCII per tvg-id generati: minuscole, [a-z0-9-]."""
    text = text.lower()
    text = re.sub(r"[^a-z0-9]+", "-", text)
    return text.strip("-") or "canale"


def parse_source(raw: str) -> tuple[dict[str, str], list[dict], dict[str, int]]:
    """Analizza il testo sorgente in (attributi header, canali grezzi, scarti).

    Ogni canale grezzo: {duration, attrs, name, directives, url}.
    Gli scarti gia' rilevabili qui (EXTINF senza URL, URL orfani, URL non
    validi) sono contati in stats con il motivo e NON producono canali.
    """
    header_attrs: dict[str, str] = {}
    stats: dict[str, int] = {}
    channels: list[dict] = []

    def discard(reason: str) -> None:
        stats[reason] = stats.get(reason, 0) + 1

    pending: dict | None = None

    def flush_pending(reason: str) -> None:
        nonlocal pending
        if pending is not None:
            discard(reason)
            pending = None

    for raw_line in raw.lstrip("\ufeff").splitlines():
        # strip() non rimuove il BOM: senza questo, un BOM in testa alla
        # sorgente farebbe perdere l'header #EXTM3U (e il suo url-tvg).
        line = raw_line.strip().lstrip("\ufeff")
        if not line:
            continue
        if line.upper().startswith("#EXTM3U"):
            for match in ATTR_RE.finditer(line):
                header_attrs.setdefault(match.group(1).lower(),
                                        match.group(2) if match.group(2) is not None else (match.group(3) or ""))
            continue
        if line.startswith("#EXTINF"):
            flush_pending("extinf_senza_url")
            m = re.match(r"^#EXTINF:\s*(-?\d+(?:\.\d+)?)\s*(.*)$", line)
            if not m:
                discard("extinf_malformato")
                continue
            duration, rest = m.group(1), m.group(2)
            attrs, name = split_extinf(rest)
            pending = {"duration": duration, "attrs": attrs, "name": name,
                       "directives": [], "url": ""}
            continue
        if line.startswith("#"):
            # Direttive di canale (#EXTVLCOPT, #KODI_PROP, ...): valgono solo
            # per il canale pendente; senza EXTINF sono orfane e si scartano.
            if pending is not None:
                pending["directives"].append(clean_text(line))
            else:
                discard("direttiva_orfana")
            continue
        # Riga non-commento: deve essere l'URL del canale pendente.
        if pending is None:
            discard("url_orfana")
            continue
        url = CONTROL_CHARS_RE.sub("", line).strip()
        if " " in url or "\t" in url:
            url = re.sub(r"\s+", "%20", url)
            stats["url_con_spazi_corretti"] = stats.get("url_con_spazi_corretti", 0) + 1
        scheme = URL_SCHEME_RE.match(url)
        if not scheme or scheme.group(1).lower() not in ("http", "https", "rtmp", "rtmps", "udp", "mms", "mmsh"):
            discard("url_non_valida")
            pending = None
            continue
        pending["url"] = url
        channels.append(pending)
        pending = None

    flush_pending("extinf_senza_url")
    return header_attrs, channels, stats


def build_outputs(header_attrs: dict[str, str], channels: list[dict],
                  stats: dict[str, int]) -> tuple[list[str], list[str]]:
    """Costruisce le righe di list.m3u (completa) e simple.m3u (minimale).

    Regole di pulizia per canale (ogni correzione e' contata in stats):
    nome sempre presente (fallback da tvg-name o da numero canale),
    group-title sempre presente e pulito, attributi vuoti rimossi,
    tvg-id univoci (suffisso -2, -3 in caso di conflitto fra stream
    diversi), duplicati esatti (tvg-id + URL) scartati.
    """
    def discard(reason: str) -> None:
        stats[reason] = stats.get(reason, 0) + 1

    def fixed(reason: str) -> None:
        stats[reason] = stats.get(reason, 0) + 1

    # Alcune sorgenti chiamano l'EPG x-tvg-url invece di url-tvg.
    epg_url = clean_attr_value(header_attrs.get("url-tvg", "")
                               or header_attrs.get("x-tvg-url", "")) or EPG_URL
    list_lines = [f'#EXTM3U url-tvg="{epg_url}"']
    simple_lines = ["#EXTM3U"]

    seen_exact: set[tuple[str, str]] = set()
    used_ids: dict[str, int] = {}
    used_chno: set[str] = set()

    for ch in channels:
        attrs = dict(ch["attrs"])
        # Attributi vuoti e quelli da scartare (tvg-shift/radio): via.
        for key in list(attrs):
            if key in DROP_ATTRS or clean_text(attrs[key]) == "":
                if clean_text(attrs[key]) == "" and key not in DROP_ATTRS:
                    fixed("attributi_vuoti_rimossi")
                del attrs[key]

        duration = ch["duration"]
        has_positive_duration = not duration.startswith("-") and float(duration or 0) > 0
        chno = clean_attr_value(attrs.get("tvg-chno", ""))
        if not chno and has_positive_duration:
            chno = str(int(float(duration)))

        name = clean_text(ch["name"])
        if not name:
            name = clean_text(attrs.get("tvg-name", ""))
            if name:
                fixed("nome_da_tvg_name")
        if not name:
            name = f"Canale {chno}" if chno else "Canale senza nome"
            fixed("nome_di_fallback")
        name = name.replace('"', "'")

        tvg_name = clean_attr_value(attrs.get("tvg-name", "")) or name
        group = clean_attr_value(attrs.get("group-title", "")).strip(", ")
        if not group:
            group = DEFAULT_GROUP
            fixed("gruppo_di_fallback")
        group = re.sub(r"\s+", " ", group).strip(", ")

        tvg_id = clean_attr_value(attrs.get("tvg-id", ""))
        if not tvg_id:
            tvg_id = slugify(name)
            fixed("tvg_id_generato")

        url = ch["url"]
        exact_key = (tvg_id, url)
        if exact_key in seen_exact:
            discard("duplicato_esatto")
            continue
        seen_exact.add(exact_key)

        if tvg_id in used_ids:
            used_ids[tvg_id] += 1
            new_id = f"{tvg_id}-{used_ids[tvg_id]}"
            while new_id in used_ids:
                used_ids[tvg_id] += 1
                new_id = f"{tvg_id}-{used_ids[tvg_id]}"
            fixed("tvg_id_univocato")
            tvg_id = new_id
        used_ids.setdefault(tvg_id, 1)

        if chno:
            if chno in used_chno:
                fixed("tvg_chno_duplicato")  # solo avviso: il canale resta, TiviMate assegna il suo numero
            used_chno.add(chno)

        logo = clean_attr_value(attrs.get("tvg-logo", "")).replace(" ", "%20")

        # Ordine canonico degli attributi per list.m3u.
        ordered: list[tuple[str, str]] = []
        if chno:
            ordered.append(("tvg-chno", chno))
        ordered.append(("tvg-id", tvg_id))
        ordered.append(("tvg-name", tvg_name))
        if logo:
            ordered.append(("tvg-logo", logo))
        ordered.append(("group-title", group))
        for key, value in attrs.items():
            if key in ("tvg-chno", "tvg-id", "tvg-name", "tvg-logo", "group-title"):
                continue
            ordered.append((key, clean_attr_value(value)))
        attr_text = " ".join(f'{k}="{v}"' for k, v in ordered)
        list_lines.append(f"#EXTINF:-1 {attr_text},{name}")
        list_lines.extend(ch["directives"])
        list_lines.append(url)

        # Vista minimale: solo numerazione e nome (niente loghi/gruppi/EPG).
        if chno:
            simple_lines.append(f'#EXTINF:-1 tvg-chno="{chno}",{name}')
        else:
            simple_lines.append(f"#EXTINF:-1,{name}")
        simple_lines.append(url)

    stats["canali_scritti"] = len(seen_exact)
    return list_lines, simple_lines


def convert_playlist_text(raw: str) -> tuple[list[str], list[str], dict[str, int]]:
    """Converte il testo sorgente nelle due playlist. Puro (testabile offline)."""
    header_attrs, channels, stats = parse_source(raw)
    stats["canali_in_input"] = len(channels) + stats.get("extinf_senza_url", 0) \
        + stats.get("url_non_valida", 0) + stats.get("extinf_malformato", 0)
    list_lines, simple_lines = build_outputs(header_attrs, channels, stats)
    return list_lines, simple_lines, stats


def write_playlist(path: Path, lines: list[str]) -> None:
    """UTF-8 senza BOM e soli LF anche su Windows (open con newline fisso)."""
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")


def print_stats(stats: dict[str, int], out_name: str, simple_name: str) -> None:
    written = stats.get("canali_scritti", 0)
    discard_reasons = ("extinf_senza_url", "extinf_malformato", "url_orfana",
                       "url_non_valida", "direttiva_orfana", "duplicato_esatto")
    discarded = sum(stats.get(r, 0) for r in discard_reasons)
    print(f"[update_m3u] Canali in input (EXTINF totali in sorgente): {stats.get('canali_in_input', 0)}")
    print(f"[update_m3u] Canali scritti in {out_name} e {simple_name}: {written}")
    print(f"[update_m3u] Canali/righe scartati: {discarded}")
    for reason in sorted(stats):
        if reason in ("canali_in_input", "canali_scritti"):
            continue
        print(f"[update_m3u]   {reason}: {stats[reason]}")


def main() -> None:
    req = urllib.request.Request(SOURCE_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        # utf-8-sig: un eventuale BOM in ingresso non deve finire nel file.
        raw = resp.read().decode("utf-8-sig")

    list_lines, simple_lines, stats = convert_playlist_text(raw)

    if stats.get("canali_scritti", 0) == 0:
        raise RuntimeError("Nessun canale valido nella lista sorgente; annullo l'aggiornamento.")

    # Validazione strutturale PRIMA di sovrascrivere i file pubblicati:
    # se qualcosa non torna, i file precedenti restano intatti.
    from validate_m3u import validate_lines

    for label, lines in ((OUTPUT_FILE.name, list_lines), (SIMPLE_FILE.name, simple_lines)):
        errors, warnings = validate_lines(lines, label)
        for w in warnings:
            print(f"[update_m3u] WARNING {label}: {w}")
        if errors:
            raise RuntimeError(f"Validazione fallita per {label}: " + "; ".join(errors))

    write_playlist(OUTPUT_FILE, list_lines)
    write_playlist(SIMPLE_FILE, simple_lines)
    print_stats(stats, OUTPUT_FILE.name, SIMPLE_FILE.name)
    print(f"[update_m3u] OK: {stats['canali_scritti']} canali salvati in "
          f"{OUTPUT_FILE.name} e {SIMPLE_FILE.name}")


if __name__ == "__main__":
    main()
