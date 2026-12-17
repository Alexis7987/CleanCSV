import asyncio
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from cleaner import FREE_ROW_LIMIT, HAS_DNSPYTHON, process_csv_bytes

BASE_DIR = Path(__file__).resolve().parent
ENV_FILE = BASE_DIR / ".env"


def _load_local_env() -> None:
    """Charge automatiquement les variables du fichier .env s'il existe."""
    if not ENV_FILE.exists():
        return
    for raw_line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


_load_local_env()

MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_MB", "10")) * 1024 * 1024

app = FastAPI(
    title="CleanCSV API",
    description="Nettoyage automatique, déduplication et vérification DNS/MX de fichiers CSV clients.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Sert le dossier static/ s'il existe, sinon expose uniquement app.js (sans exposer le code Python)
if (BASE_DIR / "static" / "app.js").exists():
    app.mount("/static", StaticFiles(directory=str(BASE_DIR / "static")), name="static")
else:
    @app.get("/static/app.js", include_in_schema=False)
    async def serve_app_js():
        js_path = BASE_DIR / "app.js"
        if not js_path.exists():
            raise HTTPException(status_code=404, detail="Fichier app.js introuvable.")
        return FileResponse(
            str(js_path),
            media_type="application/javascript",
            headers={"Cache-Control": "no-store"},
        )


def check_license_valid(license_key: Optional[str]) -> bool:
    """Vérifie si une clé Pro est valide (via .env PRO_LICENSE_KEYS ou API Lemon Squeezy)."""
    if not license_key:
        return False
    key = license_key.strip()
    if not key:
        return False

    configured_keys = [
        k.strip()
        for k in os.getenv("PRO_LICENSE_KEYS", "").split(",")
        if k.strip()
    ]
    if key in configured_keys:
        return True

    # Validation optionnelle via Lemon Squeezy License API
    if os.getenv("LEMONSQUEEZY_VALIDATE", "false").lower() == "true":
        try:
            payload = urllib.parse.urlencode({"license_key": key}).encode("utf-8")
            req = urllib.request.Request(
                "https://api.lemonsqueezy.com/v1/licenses/validate",
                data=payload,
                headers={"Accept": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=4.0) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return bool(data.get("valid"))
        except (urllib.error.URLError, TimeoutError, ValueError):
            return False

    return False


class LicenseRequest(BaseModel):
    license_key: str


@app.get("/", include_in_schema=False)
async def serve_home():
    index_path = BASE_DIR / "static" / "index.html"
    if not index_path.exists():
        index_path = BASE_DIR / "index.html"
    if not index_path.exists():
        raise HTTPException(status_code=404, detail="Interface introuvable.")
    return FileResponse(str(index_path), headers={"Cache-Control": "no-store"})


@app.get("/api/health")
async def health_check():
    return {
        "status": "ok",
        "free_row_limit": int(os.getenv("FREE_ROW_LIMIT", str(FREE_ROW_LIMIT))),
        "dnspython_active": HAS_DNSPYTHON,
        "checkout_url": os.getenv("LEMONSQUEEZY_CHECKOUT_URL", ""),
    }


@app.get("/api/sample-csv")
async def get_sample_csv():
    sample_path = BASE_DIR / "samples" / "clients_bruts_test.csv"
    if not sample_path.exists():
        sample_path = BASE_DIR / "clients_bruts_test.csv"
    if not sample_path.exists():
        raise HTTPException(status_code=404, detail="Fichier d'exemple introuvable.")
    content = sample_path.read_text(encoding="utf-8")
    return PlainTextResponse(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="clients_bruts_test.csv"'},
    )


@app.post("/api/verify-license")
async def verify_license(body: LicenseRequest):
    valid = await asyncio.to_thread(check_license_valid, body.license_key)
    if not valid:
        raise HTTPException(status_code=401, detail="Clé de licence invalide ou expirée.")
    return {"valid": True, "plan": "Pro Illimité"}


@app.post("/api/clean")
async def clean_csv_endpoint(
    file: UploadFile = File(...),
    check_mx: bool = Form(True),
    dedupe_mode: str = Form("mark"),
    phone_format: str = Form("fr_national"),
    export_delimiter: str = Form(";"),
    export_filter: str = Form("all"),
    license_key: str = Form(""),
):
    if dedupe_mode not in ("mark", "remove"):
        raise HTTPException(status_code=400, detail="Paramètre dedupe_mode invalide.")
    if phone_format not in ("fr_national", "e164"):
        raise HTTPException(status_code=400, detail="Paramètre phone_format invalide.")
    if export_delimiter not in (";", ",", "\t"):
        raise HTTPException(status_code=400, detail="Séparateur d'export invalide.")
    if export_filter not in ("all", "exploitable", "issues"):
        raise HTTPException(status_code=400, detail="Filtre d'export invalide.")

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Le fichier envoyé est vide.")
    if len(raw_bytes) > MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="Fichier trop volumineux (limite 10 Mo).")

    is_pro = await asyncio.to_thread(check_license_valid, license_key)

    try:
        result = await asyncio.to_thread(
            process_csv_bytes,
            raw_bytes=raw_bytes,
            check_mx=check_mx,
            dedupe_mode=dedupe_mode,
            phone_format=phone_format,
            export_delimiter=export_delimiter,
            export_filter=export_filter,
            is_pro=is_pro,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    result["is_pro"] = is_pro
    result["filename"] = file.filename or "export.csv"
    return result
