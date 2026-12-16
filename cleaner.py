import csv
import io
import os
import re
import socket
import subprocess
import threading
from typing import Any, Dict, List, Optional, Tuple

try:
    import dns.resolver  # type: ignore
    HAS_DNSPYTHON = True
except ImportError:
    HAS_DNSPYTHON = False

FREE_ROW_LIMIT = int(os.getenv("FREE_ROW_LIMIT", "50"))

EMAIL_REGEX = re.compile(
    r"^[a-zA-Z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?"
    r"(?:\.[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?)+$"
)

COMMON_DOMAIN_TYPOS: Dict[str, str] = {
    "gmial.com": "gmail.com",
    "gmai.com": "gmail.com",
    "gmil.com": "gmail.com",
    "gmail.fr": "gmail.com",
    "hotnail.com": "hotmail.com",
    "hotmal.com": "hotmail.com",
    "hotmial.com": "hotmail.com",
    "hotamil.com": "hotmail.com",
    "yaho.fr": "yahoo.fr",
    "yaho.com": "yahoo.com",
    "yahooo.fr": "yahoo.fr",
    "outlok.fr": "outlook.fr",
    "outlok.com": "outlook.com",
    "outllok.com": "outlook.com",
    "wanado.fr": "wanadoo.fr",
    "oragne.fr": "orange.fr",
    "ornage.fr": "orange.fr",
    "sfr.com": "sfr.fr",
    "laposte.fr": "laposte.net",
    "iclod.com": "icloud.com",
    "icoud.com": "icloud.com",
}

DISPOSABLE_DOMAINS = {
    "yopmail.com",
    "yopmail.fr",
    "tempmail.com",
    "temp-mail.org",
    "mailinator.com",
    "guerrillamail.com",
    "10minutemail.com",
    "trashmail.com",
    "jetable.org",
    "dispostable.com",
    "getnada.com",
    "mohmal.com",
}

FRENCH_PARTICLES = {"de", "du", "des", "la", "le", "les", "van", "von", "di", "da"}
CITY_LOWER_WORDS = {"en", "sur", "sous", "les", "le", "la", "de", "du", "des", "aux", "au", "lès", "lez"}

HEADER_ALIASES: Dict[str, List[str]] = {
    "full_name": ["nom complet", "fullname", "full_name", "contact", "client", "identité", "identite", "nom_complet", "name"],
    "first_name": ["prénom", "prenom", "firstname", "first_name", "given_name"],
    "last_name": ["nom", "nom de famille", "lastname", "last_name", "surname", "family_name"],
    "email": ["email", "e-mail", "mail", "courriel", "adresse email", "adresse mail", "email_brut", "email brut"],
    "phone": ["téléphone", "telephone", "tel", "tél", "mobile", "portable", "phone", "phone_number", "numéro", "numero"],
    "city": ["ville", "city", "localité", "localite", "commune", "town"],
    "company": ["entreprise", "société", "societe", "company", "organisation", "structure"],
    "amount": ["montant", "ca", "chiffre d'affaires", "panier", "prix", "total", "valeur", "amount", "revenue"],
}

_mx_cache: Dict[str, Tuple[bool, str]] = {}
_mx_lock = threading.Lock()


def decode_bytes(raw_bytes: bytes) -> Tuple[str, str]:
    """Détecte automatiquement l'encodage du fichier CSV et retourne (texte, encodage)."""
    if not raw_bytes:
        return "", "utf-8"

    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = raw_bytes.decode(enc)
            return text, enc
        except UnicodeDecodeError:
            continue

    return raw_bytes.decode("utf-8", errors="replace"), "utf-8-replace"


def detect_delimiter(sample_text: str) -> str:
    """Détecte le séparateur CSV le plus probable (;, ,, tab ou |)."""
    lines = [line for line in sample_text.splitlines() if line.strip()][:15]
    if not lines:
        return ";"

    sample = "\n".join(lines)
    candidates = [";", ",", "\t", "|"]

    try:
        dialect = csv.Sniffer().sniff(sample, delimiters="".join(candidates))
        if dialect.delimiter in candidates:
            return dialect.delimiter
    except csv.Error:
        pass

    # Fallback par comptage sur l'en-tête
    header = lines[0]
    counts = {sep: header.count(sep) for sep in candidates}
    best_sep = max(counts, key=lambda k: counts[k])
    return best_sep if counts[best_sep] > 0 else ";"


def _normalize_header_key(header: str) -> str:
    cleaned = re.sub(r"\s+", " ", header.strip().lower())
    cleaned = re.sub(r"\bbrut(e|s)?\b", "", cleaned).strip()
    cleaned = re.sub(r"\s+", " ", cleaned)
    return cleaned


def map_columns(headers: List[str]) -> Dict[str, int]:
    """Associe chaque rôle métier (email, phone, full_name, etc.) à l'index de colonne."""
    mapping: Dict[str, int] = {}
    for idx, raw_h in enumerate(headers):
        norm_h = _normalize_header_key(raw_h)
        for role, aliases in HEADER_ALIASES.items():
            if role in mapping:
                continue
            if norm_h in aliases:
                mapping[role] = idx
                break

    # Seconde passe par correspondance partielle si certains rôles manquent
    for idx, raw_h in enumerate(headers):
        norm_h = _normalize_header_key(raw_h)
        for role, aliases in HEADER_ALIASES.items():
            if role in mapping:
                continue
            if any(alias in norm_h for alias in aliases if len(alias) >= 4):
                mapping[role] = idx
                break

    return mapping


def _capitalize_compound(word: str) -> str:
    parts = word.split("-")
    return "-".join(p.capitalize() if p else "" for p in parts)


def clean_person_names(
    full_name_raw: str = "",
    first_name_raw: str = "",
    last_name_raw: str = "",
) -> Tuple[str, str]:
    """Normalise Prénom (Casse Titre) et NOM (MAJUSCULES) depuis un nom complet ou séparé."""
    fn = re.sub(r"\s+", " ", first_name_raw.strip())
    ln = re.sub(r"\s+", " ", last_name_raw.strip())

    if fn or ln:
        fn_clean = " ".join(_capitalize_compound(w.lower()) for w in fn.split(" ")) if fn else ""
        ln_clean = ln.upper() if ln else ""
        return fn_clean, ln_clean

    full = re.sub(r"\s+", " ", full_name_raw.strip())
    if not full:
        return "", ""

    tokens = full.split(" ")
    if len(tokens) == 1:
        return _capitalize_compound(tokens[0].lower()), ""

    # Détection d'une particule éventuelle avant le nom de famille (ex: Jean de La Fontaine)
    split_idx = len(tokens) - 1
    while split_idx > 1 and tokens[split_idx - 1].lower() in FRENCH_PARTICLES:
        split_idx -= 1

    first_tokens = tokens[:split_idx]
    last_tokens = tokens[split_idx:]

    fn_clean = " ".join(_capitalize_compound(t.lower()) for t in first_tokens)
    ln_clean = " ".join(t.upper() for t in last_tokens)
    return fn_clean, ln_clean


def check_domain_mx(domain: str) -> Tuple[bool, str]:
    """Vérifie l'existence d'enregistrements DNS MX (ou A en fallback) avec cache mémoire."""
    domain = domain.lower().strip()
    if not domain:
        return False, "Domaine vide"

    with _mx_lock:
        if domain in _mx_cache:
            return _mx_cache[domain]

    result: Tuple[bool, str]
    if HAS_DNSPYTHON:
        try:
            resolver = dns.resolver.Resolver()
            resolver.lifetime = 2.5
            resolver.timeout = 2.0
            answers = resolver.resolve(domain, "MX")
            if len(answers) > 0:
                result = (True, "MX valide")
            else:
                result = (False, "Aucun serveur MX")
        except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer, dns.resolver.NoNameservers):
            result = (False, "Domaine ou MX inexistant")
        except Exception:
            # En cas de réseau indisponible ou timeout DNS, on ne pénalise pas faussement
            result = (True, "MX non vérifié (timeout)")
    else:
        try:
            socket.setdefaulttimeout(2.0)
            socket.getaddrinfo(domain, None)
            result = (True, "Domaine résolu (DNS)")
        except socket.gaierror:
            result = (False, "Domaine introuvable")
        except Exception:
            result = (True, "DNS non vérifié")

    with _mx_lock:
        _mx_cache[domain] = result
    return result


def clean_and_validate_email(raw_email: str, check_mx: bool = True) -> Dict[str, Any]:
    """Nettoie, valide la syntaxe, repère les fautes de domaine et vérifie le MX d'un email."""
    cleaned = raw_email.strip().lower()
    if not cleaned:
        return {
            "email": "",
            "is_valid": False,
            "status": "Manquant",
            "detail": "Adresse email vide",
            "suggestion": "",
        }

    # Détection d'espaces internes accidentels
    if " " in cleaned:
        return {
            "email": cleaned,
            "is_valid": False,
            "status": "Invalide",
            "detail": "Contient des espaces",
            "suggestion": cleaned.replace(" ", "."),
        }

    if not EMAIL_REGEX.match(cleaned):
        return {
            "email": cleaned,
            "is_valid": False,
            "status": "Invalide",
            "detail": "Syntaxe incorrecte",
            "suggestion": "",
        }

    local_part, domain = cleaned.rsplit("@", 1)

    if domain in COMMON_DOMAIN_TYPOS:
        suggested = f"{local_part}@{COMMON_DOMAIN_TYPOS[domain]}"
        return {
            "email": cleaned,
            "is_valid": False,
            "status": "Typo domaine",
            "detail": f"Domaine suspect ({domain})",
            "suggestion": suggested,
        }

    if domain in DISPOSABLE_DOMAINS:
        return {
            "email": cleaned,
            "is_valid": False,
            "status": "Jetable",
            "detail": "Adresse temporaire / jetable",
            "suggestion": "",
        }

    if check_mx:
        mx_ok, mx_detail = check_domain_mx(domain)
        if not mx_ok:
            return {
                "email": cleaned,
                "is_valid": False,
                "status": "MX invalide",
                "detail": mx_detail,
                "suggestion": "",
            }
        return {
            "email": cleaned,
            "is_valid": True,
            "status": "Valide",
            "detail": mx_detail,
            "suggestion": "",
        }

    return {
        "email": cleaned,
        "is_valid": True,
        "status": "Valide",
        "detail": "Syntaxe OK",
        "suggestion": "",
    }


def clean_phone(raw_phone: str, fmt: str = "fr_national") -> Tuple[str, bool, bool]:
    """
    Normalise un numéro de téléphone.
    Retourne (numéro_formaté, a_été_corrigé, est_valide).
    """
    s = raw_phone.strip()
    if not s:
        return "", False, False

    has_plus = s.startswith("+")
    digits = re.sub(r"\D", "", s)
    if not digits:
        return s, False, False

    # Conversion préfixe international France (+33 / 0033 / 33XXXXXXXXX)
    if digits.startswith("0033") and len(digits) == 13:
        digits = "0" + digits[4:]
        has_plus = False
    elif (has_plus and digits.startswith("33") and len(digits) == 11) or (
        digits.startswith("33") and len(digits) == 11
    ):
        digits = "0" + digits[2:]
        has_plus = False
    elif len(digits) == 9 and digits[0] in "123456789":
        # Zéro initial perdu par Excel (ex: 612345678 -> 0612345678)
        digits = "0" + digits
        has_plus = False

    # Numéro français standard à 10 chiffres
    if len(digits) == 10 and digits.startswith("0") and digits[1] in "123456789":
        if fmt == "e164":
            formatted = "+33" + digits[1:]
        else:
            formatted = " ".join(digits[i : i + 2] for i in range(0, 10, 2))
        return formatted, (formatted != s), True

    # Numéro international générique (8 à 15 chiffres)
    if 8 <= len(digits) <= 15:
        formatted = f"+{digits}" if (has_plus or not digits.startswith("0")) else digits
        return formatted, (formatted != s), True

    return s, False, False


def clean_city(raw_city: str) -> str:
    """Standardise les noms de villes françaises et internationales."""
    s = re.sub(r"\s+", " ", raw_city.strip())
    if not s:
        return ""

    words = s.lower().split(" ")
    out_words: List[str] = []
    for i, w in enumerate(words):
        hyphen_parts = w.split("-")
        rebuilt_parts: List[str] = []
        for j, hp in enumerate(hyphen_parts):
            if (i > 0 or j > 0) and hp in CITY_LOWER_WORDS:
                rebuilt_parts.append(hp)
            else:
                rebuilt_parts.append(hp.capitalize())
        out_words.append("-".join(rebuilt_parts))
    return " ".join(out_words)


def clean_amount(raw_amount: str) -> Tuple[Optional[float], str]:
    """Extrait un montant numérique propre depuis des formats variés (1 250,50 €, 450.00$, etc.)."""
    s = raw_amount.strip()
    if not s:
        return None, ""

    # Retirer symboles monétaires et espaces insécables
    cleaned = re.sub(r"[€$£\s\u00a0\u202f]|EUR|USD", "", s, flags=re.IGNORECASE)
    if not cleaned:
        return None, ""

    # Gestion virgule/point
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            # Format européen 1.250,50
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            # Format US 1,250.50
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        cleaned = cleaned.replace(",", ".")

    try:
        val = round(float(cleaned), 2)
        return val, f"{val:.2f}"
    except ValueError:
        return None, "Erreur montant"


def process_csv_bytes(
    raw_bytes: bytes,
    check_mx: bool = True,
    dedupe_mode: str = "mark",  # "mark" | "remove"
    phone_format: str = "fr_national",  # "fr_national" | "e164"
    export_delimiter: str = ";",
    export_filter: str = "all",  # "all" | "exploitable" | "issues"
    is_pro: bool = False,
) -> Dict[str, Any]:
    """
    Nettoie et audite un fichier CSV complet.
    Retourne les métriques d'audit, les lignes structurées et le CSV nettoyé prêt à télécharger.
    """
    text, encoding_used = decode_bytes(raw_bytes)
    if not text.strip():
        raise ValueError("Le fichier CSV est vide.")

    in_delimiter = detect_delimiter(text)
    reader = csv.reader(io.StringIO(text), delimiter=in_delimiter)
    all_rows = [row for row in reader if any(cell.strip() for cell in row)]

    if len(all_rows) < 2:
        raise ValueError("Le fichier CSV doit contenir une ligne d'en-tête et au moins une ligne de données.")

    raw_headers = [h.strip() for h in all_rows[0]]
    data_rows = all_rows[1:]
    total_input_rows = len(data_rows)

    truncated = False
    if not is_pro and total_input_rows > FREE_ROW_LIMIT:
        data_rows = data_rows[:FREE_ROW_LIMIT]
        truncated = True

    col_map = map_columns(raw_headers)
    mapped_indices = set(col_map.values())
    extra_col_indices = [i for i in range(len(raw_headers)) if i not in mapped_indices and raw_headers[i]]

    # Déterminer les colonnes de sortie dynamiquement selon les colonnes détectées
    output_headers: List[str] = []
    has_name = any(k in col_map for k in ("full_name", "first_name", "last_name"))
    has_email = "email" in col_map
    has_phone = "phone" in col_map
    has_city = "city" in col_map
    has_company = "company" in col_map
    has_amount = "amount" in col_map

    if has_name:
        output_headers.extend(["Prénom", "Nom"])
    if has_email:
        output_headers.extend(["Email", "Statut_Email", "Suggestion_Email"])
    if has_phone:
        output_headers.append("Téléphone")
    if has_city:
        output_headers.append("Ville")
    if has_company:
        output_headers.append("Entreprise")
    if has_amount:
        output_headers.append("Montant_EUR")

    for idx in extra_col_indices:
        output_headers.append(raw_headers[idx])

    output_headers.extend(["Doublon", "Statut_Global"])

    seen_keys = set()
    processed_records: List[Dict[str, Any]] = []

    stats = {
        "total_input_rows": total_input_rows,
        "processed_rows": len(data_rows),
        "truncated": truncated,
        "free_limit": FREE_ROW_LIMIT,
        "exploitable_count": 0,
        "duplicate_count": 0,
        "invalid_email_count": 0,
        "mx_invalid_count": 0,
        "typo_email_count": 0,
        "phone_fixed_count": 0,
        "invalid_amount_count": 0,
        "revenue_exploitable": 0.0,
        "revenue_at_risk": 0.0,
        "encoding_detected": encoding_used,
        "delimiter_detected": in_delimiter,
        "dnspython_active": HAS_DNSPYTHON,
    }

    def get_val(row: List[str], role: str) -> str:
        idx = col_map.get(role)
        if idx is None or idx >= len(row):
            return ""
        return row[idx]

    for row_num, row in enumerate(data_rows, start=1):
        rec: Dict[str, Any] = {"_row_num": row_num}
        issues: List[str] = []

        # 1. Noms
        fn_clean, ln_clean = "", ""
        if has_name:
            fn_clean, ln_clean = clean_person_names(
                full_name_raw=get_val(row, "full_name"),
                first_name_raw=get_val(row, "first_name"),
                last_name_raw=get_val(row, "last_name"),
            )
            rec["Prénom"] = fn_clean
            rec["Nom"] = ln_clean

        # 2. Email
        email_info = {"email": "", "is_valid": True, "status": "N/A", "detail": "", "suggestion": ""}
        if has_email:
            email_info = clean_and_validate_email(get_val(row, "email"), check_mx=check_mx)
            rec["Email"] = email_info["email"]
            rec["Statut_Email"] = email_info["status"]
            rec["Suggestion_Email"] = email_info["suggestion"]

            if not email_info["is_valid"]:
                stats["invalid_email_count"] += 1
                if email_info["status"] == "MX invalide":
                    stats["mx_invalid_count"] += 1
                elif email_info["status"] == "Typo domaine":
                    stats["typo_email_count"] += 1
                issues.append(email_info["detail"])

        # 3. Téléphone
        phone_clean = ""
        if has_phone:
            phone_clean, was_fixed, phone_valid = clean_phone(get_val(row, "phone"), fmt=phone_format)
            rec["Téléphone"] = phone_clean
            if was_fixed:
                stats["phone_fixed_count"] += 1
            if get_val(row, "phone").strip() and not phone_valid:
                issues.append("Téléphone invalide")

        # 4. Ville
        if has_city:
            rec["Ville"] = clean_city(get_val(row, "city"))

        # 5. Entreprise
        if has_company:
            rec["Entreprise"] = re.sub(r"\s+", " ", get_val(row, "company").strip())

        # 6. Montant
        amount_val: Optional[float] = None
        if has_amount:
            raw_amt = get_val(row, "amount")
            amount_val, amt_str = clean_amount(raw_amt)
            rec["Montant_EUR"] = amt_str
            if raw_amt.strip() and amount_val is None:
                stats["invalid_amount_count"] += 1
                issues.append("Montant illisible")

        # 7. Colonnes supplémentaires conservées propres
        for idx in extra_col_indices:
            col_name = raw_headers[idx]
            val = row[idx].strip() if idx < len(row) else ""
            rec[col_name] = re.sub(r"\s+", " ", val)

        # 8. Détection des doublons
        dedupe_key = ""
        if has_email and email_info["email"]:
            dedupe_key = f"email:{email_info['email']}"
        elif has_name and (fn_clean or ln_clean):
            dedupe_key = f"person:{fn_clean.lower()}|{ln_clean.lower()}|{phone_clean}"

        is_duplicate = False
        if dedupe_key:
            if dedupe_key in seen_keys:
                is_duplicate = True
                stats["duplicate_count"] += 1
                issues.append("Doublon détecté")
            else:
                seen_keys.add(dedupe_key)

        rec["Doublon"] = "Doublon" if is_duplicate else "Unique"

        # 9. Statut global
        is_exploitable = (not is_duplicate) and (not has_email or email_info["is_valid"])
        rec["Statut_Global"] = "Exploitable" if is_exploitable else "À corriger"
        rec["_is_exploitable"] = is_exploitable
        rec["_is_duplicate"] = is_duplicate
        rec["_email_valid"] = (not has_email) or email_info["is_valid"]
        rec["_issues"] = issues

        if is_exploitable:
            stats["exploitable_count"] += 1
            if amount_val is not None:
                stats["revenue_exploitable"] = round(stats["revenue_exploitable"] + amount_val, 2)
        else:
            if amount_val is not None:
                stats["revenue_at_risk"] = round(stats["revenue_at_risk"] + amount_val, 2)

        if dedupe_mode == "remove" and is_duplicate:
            continue

        processed_records.append(rec)

    # Score de qualité global
    denom = max(1, stats["processed_rows"])
    stats["quality_score"] = round((stats["exploitable_count"] / denom) * 100, 1)

    # Filtrage des lignes exportées
    if export_filter == "exploitable":
        exported_records = [r for r in processed_records if r["_is_exploitable"]]
    elif export_filter == "issues":
        exported_records = [r for r in processed_records if not r["_is_exploitable"]]
    else:
        exported_records = processed_records

    # Génération du CSV propre en mémoire
    csv_buf = io.StringIO()
    writer = csv.writer(csv_buf, delimiter=export_delimiter, lineterminator="\n")
    writer.writerow(output_headers)
    for r in exported_records:
        writer.writerow([r.get(h, "") for h in output_headers])

    # Nettoyer les champs internes avant sérialisation JSON
    public_rows = []
    for r in exported_records:
        clean_obj = {h: r.get(h, "") for h in output_headers}
        clean_obj["_meta"] = {
            "row_num": r["_row_num"],
            "is_exploitable": r["_is_exploitable"],
            "is_duplicate": r["_is_duplicate"],
            "email_valid": r["_email_valid"],
            "issues": r["_issues"],
        }
        public_rows.append(clean_obj)

    return {
        "stats": stats,
        "headers": output_headers,
        "rows": public_rows,
        "csv_content": csv_buf.getvalue(),
    }
