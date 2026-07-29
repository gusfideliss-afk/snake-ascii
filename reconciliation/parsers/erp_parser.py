"""Parser de planilhas de ERP: Contas a Pagar e Contas a Receber (CSV/XLSX).

Cabecalhos variam de ERP para ERP, entao as colunas sao localizadas por uma
lista de nomes candidatos (normalizados, sem acento) em ordem de
prioridade, com opcao de mapeamento explicito via `column_map` quando o
layout foge do padrao. Nao ha adivinhacao de valores: se `date` ou
`amount` nao forem localizados, o parser falha explicitamente em vez de
gerar dados inconsistentes.
"""
from __future__ import annotations

from io import BytesIO, StringIO
from pathlib import Path
from typing import IO, Dict, List, Optional, Union

import pandas as pd

from reconciliation.models import ERPEntry, ERPKind
from reconciliation.normalization import normalize_amount, normalize_text, only_digits, parse_date_to_iso

# Ordem de prioridade: nomes mais especificos primeiro.
DEFAULT_COLUMN_CANDIDATES: Dict[str, List[str]] = {
    "date": [
        "DATA PAGAMENTO", "DATA RECEBIMENTO", "DATA COMPENSACAO", "DATA BAIXA",
        "DATA LIQUIDACAO", "DATA VENCIMENTO", "DATA EMISSAO", "DATA",
    ],
    "amount": [
        "VALOR PAGO", "VALOR RECEBIDO", "VALOR LIQUIDO", "VALOR TITULO", "VALOR",
    ],
    "doc_id": [
        "NUMERO DO DOCUMENTO", "NUMERO DOCUMENTO", "NUMERO DO TITULO", "NUMERO TITULO",
        "DOCUMENTO", "TITULO", "NSU", "ID",
    ],
    "description": [
        "HISTORICO", "DESCRICAO", "OBSERVACAO", "OBSERVACOES",
    ],
    "party": [
        "FORNECEDOR", "CLIENTE", "FAVORECIDO", "SACADO", "PAGADOR", "RAZAO SOCIAL", "NOME",
    ],
    "document_ref": [
        "CNPJ CPF", "CPF CNPJ", "CNPJ/CPF", "CPF/CNPJ", "CNPJ", "CPF",
    ],
}

REQUIRED_FIELDS = ("date", "amount")


def _normalize_header(name: object) -> str:
    return normalize_text(str(name))


def _find_column(normalized_headers: Dict[str, str], candidates: List[str]) -> Optional[str]:
    """normalized_headers: {header_normalizado: header_original}."""
    for candidate in candidates:
        if candidate in normalized_headers:
            return normalized_headers[candidate]
    for candidate in candidates:
        for norm, original in normalized_headers.items():
            if candidate in norm:
                return original
    return None


def _resolve_columns(
    columns: List[str], column_map: Optional[Dict[str, str]] = None
) -> Dict[str, Optional[str]]:
    """Resolve cada campo do ERP para uma coluna do arquivo.

    column_map (opcional) sobrescreve a deteccao automatica campo a campo,
    mas apenas quando traz um valor nao-vazio - assim o operador pode mapear
    so `date`/`amount` manualmente e deixar o resto no automatico.
    """
    normalized_headers = {_normalize_header(col): col for col in columns}
    resolved: Dict[str, Optional[str]] = {}
    for field_name, candidates in DEFAULT_COLUMN_CANDIDATES.items():
        override = (column_map or {}).get(field_name)
        if override:
            resolved[field_name] = override
        else:
            resolved[field_name] = _find_column(normalized_headers, candidates)
    return resolved


def inspect_erp_columns(
    source: Union[str, Path, bytes, IO],
    source_file: str = "",
    column_map: Optional[Dict[str, str]] = None,
) -> Dict:
    """Analisa o cabecalho de um arquivo de ERP SEM levantar erro.

    Retorna os cabecalhos disponiveis, o mapeamento automatico proposto e
    quais campos obrigatorios ficaram sem coluna - a UI usa isso para abrir
    o seletor manual de colunas quando `missing_required` nao esta vazio.
    """
    filename_hint = source_file or (str(source) if isinstance(source, (str, Path)) else "")
    df = _read_dataframe(source, filename_hint)
    df = df.dropna(how="all")
    resolved = _resolve_columns(list(df.columns), column_map)
    missing_required = [f for f in REQUIRED_FIELDS if not resolved.get(f)]
    return {
        "headers": [str(c) for c in df.columns],
        "auto_map": {k: (v if v is None else str(v)) for k, v in resolved.items()},
        "missing_required": missing_required,
    }


def _source_to_bytes(source: Union[str, Path, bytes, IO]) -> bytes:
    if isinstance(source, bytes):
        return source
    if hasattr(source, "read"):
        raw = source.read()
        return raw.encode("utf-8") if isinstance(raw, str) else raw
    return Path(source).read_bytes()


def _read_dataframe(source: Union[str, Path, bytes, IO], filename_hint: str = "") -> pd.DataFrame:
    name = filename_hint or (str(source) if isinstance(source, (str, Path)) else "")
    suffix = Path(name).suffix.lower()

    if suffix in (".xlsx", ".xls"):
        # BytesIO garante suporte a bytes/streams alem de caminhos de arquivo.
        return pd.read_excel(BytesIO(_source_to_bytes(source)))

    if suffix == ".csv" or not suffix:
        raw_bytes = _source_to_bytes(source)
        for encoding in ("utf-8-sig", "cp1252", "latin-1"):
            try:
                text = raw_bytes.decode(encoding)
                break
            except UnicodeDecodeError:
                continue
        else:
            text = raw_bytes.decode("utf-8", errors="replace")
        return pd.read_csv(StringIO(text), sep=None, engine="python")

    raise ValueError(f"Extensao de arquivo nao suportada: {suffix!r}")


def parse_erp_file(
    source: Union[str, Path, bytes, IO],
    kind: ERPKind,
    source_file: str = "",
    column_map: Optional[Dict[str, str]] = None,
) -> List[ERPEntry]:
    """Le um arquivo de Contas a Pagar/Receber e retorna ERPEntry normalizados.

    kind="PAGAR" forca valores negativos; kind="RECEBER" forca valores positivos,
    independente do sinal original na planilha.
    """
    if kind not in ("PAGAR", "RECEBER"):
        raise ValueError(f"kind invalido: {kind!r} (use 'PAGAR' ou 'RECEBER')")

    filename_hint = source_file or (str(source) if isinstance(source, (str, Path)) else "")
    df = _read_dataframe(source, filename_hint)
    df = df.dropna(how="all")

    resolved = _resolve_columns(list(df.columns), column_map)

    missing_required = [f for f in REQUIRED_FIELDS if not resolved.get(f)]
    if missing_required:
        raise ValueError(
            f"Colunas obrigatorias nao encontradas em {filename_hint or 'arquivo ERP'}: "
            f"{missing_required}. Cabecalhos disponiveis: {list(df.columns)}"
        )

    force_sign = -1 if kind == "PAGAR" else 1
    entries: List[ERPEntry] = []

    for row_number, row in df.iterrows():
        date_raw = row.get(resolved["date"])
        amount_raw = row.get(resolved["amount"])

        date_present = pd.notna(date_raw)
        amount_present = pd.notna(amount_raw) and str(amount_raw).strip() != ""

        if not date_present and not amount_present:
            continue  # linha em branco / subtotal
        if date_present != amount_present:
            raise ValueError(
                f"Linha {row_number + 2} de {filename_hint or 'arquivo ERP'}: "
                f"data e valor inconsistentes (date={date_raw!r}, amount={amount_raw!r})"
            )

        description_raw = str(row.get(resolved["description"], "") or "") if resolved["description"] else ""
        party_raw = str(row.get(resolved["party"], "") or "") if resolved["party"] else ""
        doc_id_raw = row.get(resolved["doc_id"]) if resolved["doc_id"] else None
        document_ref_raw = row.get(resolved["document_ref"]) if resolved["document_ref"] else None

        entries.append(
            ERPEntry(
                doc_id=str(doc_id_raw).strip() if pd.notna(doc_id_raw) else "",
                date=parse_date_to_iso(date_raw),
                amount=normalize_amount(amount_raw, force_sign=force_sign),
                description=normalize_text(description_raw),
                description_raw=description_raw,
                party=normalize_text(party_raw),
                party_raw=party_raw,
                document_ref=only_digits(document_ref_raw) if pd.notna(document_ref_raw) else "",
                kind=kind,
                source_file=filename_hint,
            )
        )

    return entries
