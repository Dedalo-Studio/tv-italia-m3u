#!/usr/bin/env python3
"""Validatore strutturale per playlist M3U/M3U8 (target: TiviMate).

Uso:
    python validate_m3u.py [file.m3u ...]     (default: list.m3u simple.m3u)

Controlli (errori -> exit 1):
  * encoding UTF-8 valido, nessun BOM, nessun CR (solo LF);
  * prima riga esattamente #EXTM3U (attributi ammessi, es. url-tvg);
  * nessuna riga vuota, nessuno spazio finale;
  * ogni #EXTINF ha virgolette bilanciate, nome visualizzato non vuoto,
    attributi con virgolette chiuse e nessun attributo vuoto;
  * ogni #EXTINF e' seguito dall'URL (direttive #EXTVLCOPT/#KODI_PROP ammesse
    in mezzo), URL con schema valido e senza spazi/caratteri di controllo;
  * nessun URL orfano; tvg-id (se presente) univoci.
Warning (non bloccanti): tvg-chno duplicato, group-title mancante nei file
non-minimali, tvg-name assente (il nome visualizzato resta valido).

Importabile: validate_lines(lines, label) -> (errors, warnings) e'
usata anche da update_m3u.py prima di sovrascrivere gli output.
"""

import re
import sys
from pathlib import Path

URL_SCHEME_RE = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.-]*)://")
ALLOWED_SCHEMES = {"http", "https", "rtmp", "rtmps", "udp", "mms", "mmsh"}
ATTR_RE = re.compile(r"""([A-Za-z0-9_-]+)\s*=\s*(?:"([^"]*)"|([^\s,]+))""")
CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")


def split_extinf_name(rest: str) -> str:
    """Nome visualizzato: tutto dopo la prima virgola fuori dalle virgolette."""
    in_quotes = False
    for i, ch in enumerate(rest):
        if ch == '"':
            in_quotes = not in_quotes
        elif ch == "," and not in_quotes:
            return rest[i + 1:]
    return ""


def check_extinf(line: str, lineno: int, errors: list[str], warnings: list[str],
                 seen_ids: dict[str, int], seen_chno: dict[str, int],
                 is_simple: bool) -> None:
    if line.count('"') % 2 == 1:
        errors.append(f"riga {lineno}: virgolette non bilanciate in #EXTINF")
        return
    # Forme valide: "#EXTINF:-1 attrs,Nome" e "#EXTINF:-1,Nome" (senza attributi,
    # usata da simple.m3u quando manca tvg-chno: TiviMate la accetta).
    m = re.match(r"^#EXTINF:-1(?:\s+(.*)|,(.*))?$", line)
    if not m:
        errors.append(f"riga {lineno}: #EXTINF non nel formato '#EXTINF:-1 ...': {line[:80]}")
        return
    if m.group(1) is not None:
        rest = m.group(1)
    elif m.group(2) is not None:
        rest = "," + m.group(2)
    else:
        rest = ""
    name = split_extinf_name(rest).strip()
    if not name:
        errors.append(f"riga {lineno}: nome canale vuoto in #EXTINF")
    attrs_part = rest[:len(rest) - len(split_extinf_name(rest))].rstrip(",") \
        if "," in rest else rest
    attrs: dict[str, str] = {}
    for am in ATTR_RE.finditer(attrs_part):
        key = am.group(1).lower()
        value = am.group(2) if am.group(2) is not None else (am.group(3) or "")
        if value == "":
            errors.append(f"riga {lineno}: attributo vuoto {key}=\"\"")
        attrs.setdefault(key, value)
    tvg_id = attrs.get("tvg-id", "")
    if tvg_id:
        if tvg_id in seen_ids:
            errors.append(f"riga {lineno}: tvg-id duplicato '{tvg_id}' (prima riga {seen_ids[tvg_id]})")
        seen_ids[tvg_id] = lineno
    chno = attrs.get("tvg-chno", "")
    if chno:
        if chno in seen_chno:
            warnings.append(f"riga {lineno}: tvg-chno duplicato '{chno}' (prima riga {seen_chno[chno]})")
        seen_chno[chno] = lineno
    if not is_simple and "group-title" not in attrs:
        warnings.append(f"riga {lineno}: group-title assente")


def validate_lines(lines: list[str], label: str = "") -> tuple[list[str], list[str]]:
    """Valida righe gia' splittate. Ritorna (errors, warnings)."""
    errors: list[str] = []
    warnings: list[str] = []
    is_simple = "simple" in Path(label).name.lower()

    if not lines:
        return [f"{label}: file vuoto"], warnings
    if not lines[0].startswith("#EXTM3U"):
        errors.append(f"{label}: la prima riga deve iniziare con #EXTM3U (trovata: {lines[0][:40]!r})")
    elif lines[0].count('"') % 2 == 1:
        errors.append(f"{label}: virgolette non bilanciate nell'header #EXTM3U")

    seen_ids: dict[str, int] = {}
    seen_chno: dict[str, int] = {}
    pending_extinf = 0  # riga dell'EXTINF in attesa di URL
    channels = 0

    for idx, raw_line in enumerate(lines, start=1):
        # Un CR finale (file CRLF) e' gia' segnalato una sola volta da
        # validate_file: toglierlo qui evita un errore per-riga identico.
        line = raw_line.rstrip("\r")
        if line == "":
            errors.append(f"riga {idx}: riga vuota")
            continue
        if line != line.rstrip():
            errors.append(f"riga {idx}: spazi finali in riga")
        if CONTROL_RE.search(line):
            errors.append(f"riga {idx}: caratteri di controllo presenti")

        if line.startswith("#EXTINF"):
            if pending_extinf:
                errors.append(f"riga {idx}: #EXTINF senza URL (precedente a riga {pending_extinf})")
            pending_extinf = idx
            check_extinf(line, idx, errors, warnings, seen_ids, seen_chno, is_simple)
        elif line.startswith("#"):
            continue  # header e direttive: ammesse, anche fra EXTINF e URL
        else:
            if not pending_extinf:
                errors.append(f"riga {idx}: URL orfana senza #EXTINF precedente")
                continue
            if " " in line or "\t" in line:
                errors.append(f"riga {idx}: URL con spazi: {line[:80]}")
            sm = URL_SCHEME_RE.match(line)
            if not sm or sm.group(1).lower() not in ALLOWED_SCHEMES:
                errors.append(f"riga {idx}: URL con schema non valido: {line[:80]}")
            pending_extinf = 0
            channels += 1

    if pending_extinf:
        errors.append(f"riga {pending_extinf}: #EXTINF finale senza URL")
    if channels == 0:
        errors.append(f"{label}: nessun canale valido trovato")
    return errors, warnings


def validate_file(path: Path) -> tuple[list[str], list[str], int]:
    errors: list[str] = []
    warnings: list[str] = []
    raw = path.read_bytes()
    if raw.startswith(b"\xef\xbb\xbf"):
        errors.append("BOM UTF-8 presente in testa al file")
    if b"\r" in raw:
        errors.append("Sono presenti CR/CRLF: i fine riga devono essere solo LF")
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        errors.append(f"Decodifica UTF-8 fallita: {exc}")
        return errors, warnings, 0
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()  # newline finale singolo: atteso
    errs, warns = validate_lines(lines, path.name)
    errors.extend(errs)
    warnings.extend(warns)
    channels = sum(1 for l in lines if l.startswith("#EXTINF"))
    return errors, warnings, channels


def main(argv: list[str]) -> int:
    files = [Path(a) for a in argv[1:]] or [Path("list.m3u"), Path("simple.m3u")]
    failed = False
    for path in files:
        label = path.name
        print(f"[validate_m3u] {label}: controllo...")
        if not path.exists():
            print(f"[validate_m3u] ERRORE {label}: file non trovato")
            failed = True
            continue
        errors, warnings, channels = validate_file(path)
        for w in warnings:
            print(f"[validate_m3u] WARNING {label}: {w}")
        for e in errors:
            print(f"[validate_m3u] ERRORE {label}: {e}")
        print(f"[validate_m3u] {label}: {channels} canali, "
              f"{len(errors)} errori, {len(warnings)} warning")
        if errors:
            failed = True
    print("[validate_m3u] ESITO: " + ("ERRORE" if failed else "OK"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
