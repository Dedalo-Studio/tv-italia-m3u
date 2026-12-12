#!/usr/bin/env python3
"""Scarica la lista TV italiana LCN e la converte in M3U standard per TiviMate.

La conversione e' una pipeline esplicita e validata:

1. parsing riga per riga (stato: EXTINF pendente -> direttive -> URL),
2. pulizia di ogni canale (nome e gruppo sempre presenti, attributi vuoti
   rimossi, virgolette/caratteri di controllo sanificati, URL ripuliti),
3. deduplica sicura (duplicati esatti scartati; tvg-id in conflitto resi
   univoci, mai a scapito di stream diversi con lo stesso titolo),
4. allineamento EPG: header con url-tvg/x-tvg-url, tvg-id riscritto con
   l'id esatto XMLTV e logo recuperato da icona EPG o tabella di fallback,
5. validazione strutturale del risultato (validate_m3u) PRIMA di scrivere,
6. scrittura UTF-8 con soli LF, senza BOM; report di copertura logo/tvg-id.

Ogni run stampa le statistiche: canali in input, scritti e scartati con il
motivo esatto, cosi' un calo anomalo e' visibile subito nei log di GitHub
Actions invece di comparire come "canali mancanti" su TiviMate.
"""

import re
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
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

# Fallback loghi per tvg-id (URL HTTPS verificate sulla sorgente): usati solo
# se il canale arriva senza tvg-logo e l'icona non e' recuperabile dall'EPG.
LOGO_FALLBACK: dict[str, str] = {
    '20': 'https://api.superguidatv.it/v1/channels/443/logo?width=120&theme=dark',
    'antena-monden': 'https://assets.antenaplay.ro/2023/04/13/MrwirFrMppGIcWVNzlGK.png',
    'antena1': 'https://assets.antenaplay.ro/2022/10/20/6fiwx2Ydv5JBEsCShluH.png',
    'boing': 'https://api.superguidatv.it/v1/channels/195/logo?width=120&theme=dark',
    'canale-5': 'https://api.superguidatv.it/v1/channels/187/logo?width=120&theme=dark',
    'cartoonito': 'https://api.superguidatv.it/v1/channels/196/logo?width=120&theme=dark',
    'cielo': 'https://api.superguidatv.it/v1/channels/239/logo?width=120&theme=dark',
    'cine34': 'https://api.superguidatv.it/v1/channels/574/logo?width=120&theme=dark',
    'comedy-play': 'https://assets.antenaplay.ro/2023/04/13/AUZDYJFeAKhziBVlUWTK.png',
    'dmax': 'https://api.superguidatv.it/v1/channels/256/logo?width=120&theme=dark',
    'focus': 'https://api.superguidatv.it/v1/channels/249/logo?width=120&theme=dark',
    'frisbee': 'https://api.superguidatv.it/v1/channels/246/logo?width=120&theme=dark',
    'giallo': 'https://api.superguidatv.it/v1/channels/244/logo?width=120&theme=dark',
    'iris': 'https://api.superguidatv.it/v1/channels/192/logo?width=120&theme=dark',
    'italia-1': 'https://api.superguidatv.it/v1/channels/188/logo?width=120&theme=dark',
    'italia-2': 'https://api.superguidatv.it/v1/channels/191/logo?width=120&theme=dark',
    'italiana': 'https://api.superguidatv.it/v1/channels/230/logo?width=120&theme=dark',
    'k2': 'https://api.superguidatv.it/v1/channels/245/logo?width=120&theme=dark',
    'la-5': 'https://api.superguidatv.it/v1/channels/190/logo?width=120&theme=dark',
    'la7': 'https://api.superguidatv.it/v1/channels/253/logo?width=120&theme=dark',
    'la7-cinema': 'https://api.superguidatv.it/v1/channels/254/logo?width=120&theme=dark',
    'mediaset-extra': 'https://api.superguidatv.it/v1/channels/194/logo?width=120&theme=dark',
    'nove': 'https://api.superguidatv.it/v1/channels/238/logo?width=120&theme=dark',
    'protv': 'https://cmero-ott-images-avod.ssl.cdn.cra.cz/rx/23daa37d-7b69-41ab-90ab-383cc67f3c05.png?default=b507a3ad-e712-494d-9667-5274d0c05bca',
    'r101': 'https://api.superguidatv.it/v1/channels/463/logo?width=120&theme=dark',
    'radio-105': 'https://api.superguidatv.it/v1/channels/460/logo?width=120&theme=dark',
    'rai-1': 'https://api.superguidatv.it/v1/channels/217/logo?width=120&theme=dark',
    'rai-2': 'https://api.superguidatv.it/v1/channels/218/logo?width=120&theme=dark',
    'rai-3': 'https://api.superguidatv.it/v1/channels/219/logo?width=120&theme=dark',
    'rai-4': 'https://api.superguidatv.it/v1/channels/220/logo?width=120&theme=dark',
    'rai-5': 'https://api.superguidatv.it/v1/channels/221/logo?width=120&theme=dark',
    'rai-gulp': 'https://api.superguidatv.it/v1/channels/228/logo?width=120&theme=dark',
    'rai-movie': 'https://api.superguidatv.it/v1/channels/229/logo?width=120&theme=dark',
    'rai-premium': 'https://api.superguidatv.it/v1/channels/225/logo?width=120&theme=dark',
    'rai-sport-hd': 'https://api.superguidatv.it/v1/channels/223/logo?width=120&theme=dark',
    'rai-storia': 'https://api.superguidatv.it/v1/channels/226/logo?width=120&theme=dark',
    'rai-yoyo': 'https://api.superguidatv.it/v1/channels/227/logo?width=120&theme=dark',
    'rainews24': 'https://api.superguidatv.it/v1/channels/222/logo?width=120&theme=dark',
    'real-time': 'https://api.superguidatv.it/v1/channels/255/logo?width=120&theme=dark',
    'rete-4': 'https://api.superguidatv.it/v1/channels/189/logo?width=120&theme=dark',
    'sportitalia': 'https://api.superguidatv.it/v1/channels/54/logo?width=120&theme=dark',
    'sportitalia-solocalcio': 'https://api.superguidatv.it/v1/channels/54/logo?width=120&theme=dark',
    'tele-norba': 'https://portiamovalore.uniba.it/uploads/loghi/Logo%20telenorba_1579780216.png',
    'tgcom24': 'https://api.superguidatv.it/v1/channels/197/logo?width=120&theme=dark',
    'top-crime': 'https://api.superguidatv.it/v1/channels/193/logo?width=120&theme=dark',
    'tv8': 'https://api.superguidatv.it/v1/channels/237/logo?width=120&theme=dark',
    'twenty-seven': 'https://api.superguidatv.it/v1/channels/601/logo?width=120&theme=dark',
    'warner-tv': 'https://api.superguidatv.it/v1/channels/1344181813/logo?width=120&theme=dark',
}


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


def normalize_key(text: str) -> str:
    """Chiave di confronto EPG: minuscole, senza accenti ne' punteggiatura.

    `Rai 1`, `rai-1` e `Rai1.it` collassano su chiavi confrontabili
    (`rai1`), cosi' un tvg-id sorgente scritto in modo diverso dall'id EPG
    viene comunque riconosciuto e poi riscritto con l'id EPG esatto.
    """
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9]", "", text.lower())


def parse_epg(epg_text: str) -> dict[str, dict]:
    """Analizza un XMLTV: {id_esatto_epg: {"names": [...], "icon": url|None}}."""
    # bytes: un XMLTV ha dichiarazione encoding, rifiutata da ET su str unicode
    root = ET.fromstring(epg_text.encode("utf-8"))
    epg: dict[str, dict] = {}
    for channel in root.findall("channel"):
        cid = (channel.get("id") or "").strip()
        if not cid:
            continue
        names = [(dn.text or "").strip() for dn in channel.findall("display-name")]
        icon_el = channel.find("icon")
        icon = (icon_el.get("src") or "").strip() if icon_el is not None else ""
        epg[cid] = {"names": [n for n in names if n], "icon": icon or None}
    return epg


def build_epg_lookup(epg: dict[str, dict]) -> dict[str, str]:
    """Mappa chiave normalizzata (display-name o id) -> id esatto EPG."""
    lookup: dict[str, str] = {}
    for cid, info in epg.items():
        for key_text in [cid, *info["names"]]:
            key = normalize_key(key_text)
            if key and key not in lookup:  # primo vince: niente alias ambiguita'
                lookup[key] = cid
    return lookup


def resolve_epg_url(header_attrs: dict[str, str]) -> str:
    """URL EPG per l'header: url-tvg (o x-tvg-url) della sorgente, o il default."""
    url = clean_attr_value(header_attrs.get("url-tvg", "")
                           or header_attrs.get("x-tvg-url", ""))
    return url if url.startswith("https://") else EPG_URL


def fetch_epg_text(epg_url: str) -> str | None:
    """Scarica l'XMLTV per allineamento id/loghi. Best effort: None se giu'.

    Senza EPG il converter continua con id/loghi della sorgente e la tabella
    di fallback, e lo segnala nel log (mai un blocco totale dell'aggiornamento).
    """
    if not epg_url.startswith("https://"):
        print(f"[update_m3u] WARNING: URL EPG non HTTPS ignorata: {epg_url}")
        return None
    try:
        req = urllib.request.Request(epg_url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read().decode("utf-8-sig", errors="replace")
    except Exception as exc:  # rete/HTTP: log e si prosegue senza allineamento
        print(f"[update_m3u] WARNING: EPG non scaricabile da {epg_url}: {exc}")
        return None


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
                  stats: dict, epg: dict[str, dict] | None = None) -> tuple[list[str], list[str]]:
    """Costruisce le righe di list.m3u (completa) e simple.m3u (minimale).

    Regole di pulizia per canale (ogni correzione e' contata in stats):
    nome sempre presente (fallback da tvg-name o da numero canale),
    group-title sempre presente e pulito, attributi vuoti rimossi,
    tvg-id univoci (suffisso -2, -3 in caso di conflitto fra stream
    diversi), duplicati esatti (tvg-id + URL) scartati.

    Se `epg` e' fornito (XMLTV scaricato), il tvg-id viene allineato all'id
    esatto dell'EPG (match su display-name/tvg-name/id normalizzati) e il
    logo mancante viene recuperato dall'icona EPG; in mancanza di EPG vale
    la tabella LOGO_FALLBACK. I canali senza logo o senza match EPG sono
    elencati in stats (senza_logo_nomi / id_senza_epg_nomi) e nel log finale.
    """
    def discard(reason: str) -> None:
        stats[reason] = stats.get(reason, 0) + 1

    def fixed(reason: str) -> None:
        stats[reason] = stats.get(reason, 0) + 1

    epg_url = resolve_epg_url(header_attrs)
    # url-tvg e' letto da TiviMate (anche base gratuita: una sola sorgente
    # EPG dall'header); x-tvg-url e' lo stesso valore per i player che
    # usano il nome alternativo. Entrambi puntano allo stesso XMLTV.
    list_lines = [f'#EXTM3U url-tvg="{epg_url}" x-tvg-url="{epg_url}"']
    simple_lines = ["#EXTM3U"]

    epg_lookup = build_epg_lookup(epg) if epg else {}
    senza_logo_nomi: list[str] = []
    id_senza_epg_nomi: list[str] = []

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

        # Allineamento EPG: il tvg-id deve essere IDENTICO all'id XMLTV,
        # altrimenti TiviMate non associa la guida. Si prova, in ordine,
        # tvg-name, nome visualizzato e tvg-id sorgente gia' presente.
        raw_id = clean_attr_value(attrs.get("tvg-id", ""))
        epg_icon = None
        tvg_id = raw_id
        if epg:
            matched_id = None
            for candidate in (tvg_name, name, raw_id):
                matched_id = epg_lookup.get(normalize_key(candidate))
                if matched_id:
                    break
            if matched_id:
                epg_icon = epg[matched_id]["icon"]
                if not raw_id:
                    fixed("tvg_id_da_epg")
                elif raw_id != matched_id:
                    fixed("tvg_id_allineato_epg")
                tvg_id = matched_id
            else:
                id_senza_epg_nomi.append(name)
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

        # Logo: deve essere un URL HTTPS diretto. http viene promosso a
        # https; URL relativi/altri schemi vengono scartati e si ripiega su
        # icona EPG, poi tabella LOGO_FALLBACK per tvg-id finale.
        logo = clean_attr_value(attrs.get("tvg-logo", "")).replace(" ", "%20")
        if logo.startswith("http://"):
            logo = "https://" + logo[len("http://"):]
            fixed("logo_promoso_https")
        elif logo and not logo.startswith("https://"):
            fixed("logo_non_https_scartato")
            logo = ""
        if not logo and epg_icon:
            logo = clean_attr_value(epg_icon).replace(" ", "%20")
            if logo:
                fixed("logo_da_epg")
        if not logo:
            logo = LOGO_FALLBACK.get(tvg_id, "")
            if logo:
                fixed("logo_da_fallback")

        stats["canali_con_tvg_id"] = stats.get("canali_con_tvg_id", 0) + 1
        if logo:
            stats["canali_con_logo"] = stats.get("canali_con_logo", 0) + 1
        else:
            senza_logo_nomi.append(name)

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
    stats["senza_logo_nomi"] = senza_logo_nomi
    stats["id_senza_epg_nomi"] = id_senza_epg_nomi
    return list_lines, simple_lines


def convert_playlist_text(raw: str, epg_text: str | None = None) -> tuple[list[str], list[str], dict]:
    """Converte il testo sorgente nelle due playlist. Puro (testabile offline).

    `epg_text` e' il contenuto XMLTV (opzionale): se presente, tvg-id e
    loghi vengono allineati/recuperati dall'EPG anche nei test, senza rete.
    """
    header_attrs, channels, stats = parse_source(raw)
    stats["canali_in_input"] = len(channels) + stats.get("extinf_senza_url", 0) \
        + stats.get("url_non_valida", 0) + stats.get("extinf_malformato", 0)
    epg = parse_epg(epg_text) if epg_text else None
    list_lines, simple_lines = build_outputs(header_attrs, channels, stats, epg)
    return list_lines, simple_lines, stats


def write_playlist(path: Path, lines: list[str]) -> None:
    """UTF-8 senza BOM e soli LF anche su Windows (open con newline fisso)."""
    with path.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(lines) + "\n")


def _pct(part: int, total: int) -> str:
    return f"{(100.0 * part / total):.1f}%" if total else "n/a"


def print_stats(stats: dict, out_name: str, simple_name: str) -> None:
    written = stats.get("canali_scritti", 0) or 0
    discard_reasons = ("extinf_senza_url", "extinf_malformato", "url_orfana",
                       "url_non_valida", "direttiva_orfana", "duplicato_esatto")
    discarded = sum(stats.get(r, 0) or 0 for r in discard_reasons)
    print(f"[update_m3u] Canali in input (EXTINF totali in sorgente): {stats.get('canali_in_input', 0)}")
    print(f"[update_m3u] Canali scritti in {out_name} e {simple_name}: {written}")
    print(f"[update_m3u] Canali/righe scartati: {discarded}")
    con_logo = stats.get("canali_con_logo", 0) or 0
    con_id = stats.get("canali_con_tvg_id", 0) or 0
    print(f"[update_m3u] Copertura logo: {con_logo}/{written} ({_pct(con_logo, written)}); "
          f"tvg-id: {con_id}/{written} ({_pct(con_id, written)})")
    for key, label in (("senza_logo_nomi", "canali senza logo"),
                       ("id_senza_epg_nomi", "canali senza match EPG (tvg-id non allineato)")):
        names = stats.get(key) or []
        if names:
            print(f"[update_m3u] WARNING {label}: {', '.join(names)}")
    for reason in sorted(stats):
        if reason in ("canali_in_input", "canali_scritti", "canali_con_logo",
                      "canali_con_tvg_id", "senza_logo_nomi", "id_senza_epg_nomi"):
            continue
        print(f"[update_m3u]   {reason}: {stats[reason]}")


def main() -> None:
    req = urllib.request.Request(SOURCE_URL, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=20) as resp:
        # utf-8-sig: un eventuale BOM in ingresso non deve finire nel file.
        raw = resp.read().decode("utf-8-sig")

    # EPG XMLTV della sorgente (o default): scaricata per allineare tvg-id
    # e recuperare i loghi mancanti. Best effort: se non arriva, si prosegue
    # con tabella fallback e i canali scoperti finiscono nel log finale.
    epg_url = resolve_epg_url(parse_source(raw)[0])
    epg_text = fetch_epg_text(epg_url)
    if epg_text:
        try:
            parse_epg(epg_text)  # verifica sintassi prima dell'uso
        except Exception as exc:
            print(f"[update_m3u] WARNING: EPG non valida da {epg_url}: {exc}")
            epg_text = None

    list_lines, simple_lines, stats = convert_playlist_text(raw, epg_text)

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
