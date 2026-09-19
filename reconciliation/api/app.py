"""API FastAPI: expoe a ReconciliationSession para o frontend HTML/CSS/JS.

Estado em memoria, sessao unica por processo - esta e uma ferramenta local
de uso individual pelo operador financeiro, entao nao ha multi-tenancy nem
persistencia: os arquivos sao carregados, conciliados e exportados dentro
da mesma execucao do servidor.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from reconciliation.export.report import export_report
from reconciliation.parsers.erp_parser import inspect_erp_columns
from reconciliation.session import ReconciliationSession

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(title="Conciliacao Bancaria - Consulting Now", version="1.0.0")

# Sessao unica em memoria.
_session = ReconciliationSession()


def get_session() -> ReconciliationSession:
    return _session


def reset_session() -> None:
    global _session
    _session = ReconciliationSession()


# ------------------------------------------------------------------ Schemas ---


class ManualMatchBody(BaseModel):
    bank_ids: List[str]
    erp_ids: List[str]
    user: str = "operador"


class UserBody(BaseModel):
    user: str = "operador"


class BankFeeBody(BaseModel):
    bank_id: str
    category: str
    user: str = "operador"
    detail: str = ""


def _guard(action) -> object:
    """Executa uma acao da sessao convertendo ValueError em HTTP 400."""
    try:
        return action()
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ------------------------------------------------------------------- Rotas ----


@app.get("/api/state")
def api_state():
    return get_session().state_dict()


@app.post("/api/reset")
def api_reset():
    reset_session()
    return get_session().state_dict()


def _parse_map(raw: Optional[str]) -> Optional[dict]:
    """Interpreta um column_map recebido como string JSON (Form)."""
    if not raw:
        return None
    try:
        data = json.loads(raw)
    except (ValueError, TypeError) as exc:
        raise HTTPException(status_code=400, detail="Mapeamento de colunas invalido (JSON).") from exc
    if not isinstance(data, dict):
        raise HTTPException(status_code=400, detail="Mapeamento de colunas deve ser um objeto.")
    return {k: v for k, v in data.items() if v}


@app.post("/api/erp/inspect")
async def api_erp_inspect(arquivo: UploadFile = File(...)):
    """Analisa o cabecalho de um arquivo de ERP e propoe o mapeamento de colunas."""
    raw = await arquivo.read()
    return _guard(lambda: inspect_erp_columns(raw, source_file=arquivo.filename or ""))


@app.post("/api/upload")
async def api_upload(
    ofx: UploadFile = File(...),
    pagar: Optional[UploadFile] = File(None),
    receber: Optional[UploadFile] = File(None),
    pagar_map: Optional[str] = Form(None),
    receber_map: Optional[str] = Form(None),
    user: str = Form("operador"),
):
    reset_session()
    session = get_session()

    ofx_bytes = await ofx.read()
    pagar_column_map = _parse_map(pagar_map)
    receber_column_map = _parse_map(receber_map)

    def _load():
        session.load_ofx(ofx_bytes)
        if pagar is not None:
            session.load_erp(pagar_bytes, kind="PAGAR", source_file=pagar.filename or "pagar", column_map=pagar_column_map)
        if receber is not None:
            session.load_erp(receber_bytes, kind="RECEBER", source_file=receber.filename or "receber", column_map=receber_column_map)
        session.run_engine(user=user)

    pagar_bytes = await pagar.read() if pagar is not None else b""
    receber_bytes = await receber.read() if receber is not None else b""

    _guard(_load)
    return session.state_dict()


@app.post("/api/match/manual")
def api_manual_match(body: ManualMatchBody):
    session = get_session()
    _guard(lambda: session.manual_match(body.bank_ids, body.erp_ids, user=body.user))
    return session.state_dict()


@app.post("/api/match/{match_id}/confirm")
def api_confirm(match_id: str, body: UserBody):
    session = get_session()
    _guard(lambda: session.confirm_match(match_id, user=body.user))
    return session.state_dict()


@app.post("/api/match/{match_id}/reject")
def api_reject(match_id: str, body: UserBody):
    session = get_session()
    _guard(lambda: session.reject_match(match_id, user=body.user))
    return session.state_dict()


@app.post("/api/bank-fee")
def api_bank_fee(body: BankFeeBody):
    session = get_session()
    _guard(
        lambda: session.write_off_bank_fee(
            body.bank_id, body.category, user=body.user, detail=body.detail
        )
    )
    return session.state_dict()


@app.delete("/api/bank-fee/{fee_id}")
def api_undo_bank_fee(fee_id: str, user: str = "operador"):
    session = get_session()
    _guard(lambda: session.undo_bank_fee(fee_id, user=user))
    return session.state_dict()


@app.get("/api/export")
def api_export(fmt: str = "xlsx"):
    session = get_session()
    if not session.bank_by_id:
        raise HTTPException(status_code=400, detail="Nenhum extrato carregado para exportar")
    payload = _guard(lambda: export_report(session, None, fmt=fmt))

    if fmt == "csv":
        media = "text/csv"
        filename = "conciliacao.csv"
    else:
        media = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        filename = "conciliacao.xlsx"

    return Response(
        content=payload,
        media_type=media,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@app.get("/api/save")
def api_save(user: str = "operador"):
    session = get_session()
    if not session.bank_by_id:
        raise HTTPException(status_code=400, detail="Nenhuma conciliacao carregada para salvar")
    payload = json.dumps(session.to_project(operator=user), ensure_ascii=False, indent=2).encode("utf-8")
    return Response(
        content=payload,
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="conciliacao.concil.json"'},
    )


@app.post("/api/load")
async def api_load(projeto: UploadFile = File(...)):
    raw = await projeto.read()
    try:
        data = json.loads(raw)
    except (ValueError, UnicodeDecodeError) as exc:
        raise HTTPException(status_code=400, detail="Arquivo de projeto invalido (JSON ilegivel).") from exc

    global _session
    _session = _guard(lambda: ReconciliationSession.from_project(data))
    return get_session().state_dict()


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")


# Assets estaticos (styles.css, app.js). Montado por ultimo para nao capturar /api.
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
