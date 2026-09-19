"use strict";

/* ------------------------------------------------------------------ estado */
let STATE = null;                 // ultimo state_dict() do servidor
let selBank = null;               // id do lancamento de banco selecionado
let selErp = new Set();           // ids de ERP selecionados
let feeTargetId = null;           // banco alvo do modal de tarifa

const $ = (id) => document.getElementById(id);
const op = () => ($("operatorName").value.trim() || "operador");

/* ------------------------------------------------------------- utilidades */
function fmtMoney(v) {
  if (v === "" || v === null || v === undefined) return "—";
  const n = Number(v);
  const s = n.toLocaleString("pt-BR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return "R$ " + s;
}
function fmtDate(iso) {
  if (!iso) return "";
  const [y, m, d] = String(iso).split("-");
  return d && m && y ? `${d}/${m}/${y}` : iso;
}
function esc(s) {
  return String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
}
function amtClass(v) { return Number(v) < 0 ? "neg" : "pos"; }

let toastTimer = null;
function toast(msg, isErr) {
  const t = $("toast");
  t.textContent = msg;
  t.className = isErr ? "err show" : "show";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.className = ""; }, 3200);
}

async function api(method, url, body) {
  const opts = { method, headers: {} };
  if (body !== undefined) { opts.headers["Content-Type"] = "application/json"; opts.body = JSON.stringify(body); }
  const res = await fetch(url, opts);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Erro ${res.status}`);
  return data;
}

/* ------------------------------------------------------ tela de upload */
const files = { ofx: null, pagar: null, receber: null };

function wireDrop(kind) {
  const input = $(`file-${kind}`);
  input.addEventListener("change", () => {
    const f = input.files[0] || null;
    files[kind] = f;
    const drop = $(`drop-${kind}`);
    const nameEl = $(`name-${kind}`);
    if (f) {
      drop.classList.add("has-file");
      nameEl.textContent = f.name;
    } else {
      drop.classList.remove("has-file");
    }
    $("btnConciliar").disabled = !files.ofx;
  });
}
["ofx", "pagar", "receber"].forEach(wireDrop);

$("btnConciliar").addEventListener("click", async () => {
  if (!files.ofx) return;
  const btn = $("btnConciliar");
  btn.disabled = true;
  btn.innerHTML = '<span class="spinner"></span> Conciliando...';
  $("uploadErr").classList.remove("show");

  const fd = new FormData();
  fd.append("ofx", files.ofx);
  if (files.pagar) fd.append("pagar", files.pagar);
  if (files.receber) fd.append("receber", files.receber);
  fd.append("user", op());

  try {
    // Se o cabeçalho do ERP fugir do padrão, pede o mapeamento manual antes de enviar.
    if (files.pagar) {
      const map = await ensureColumnMap(files.pagar);
      if (map) fd.append("pagar_map", JSON.stringify(map));
    }
    if (files.receber) {
      const map = await ensureColumnMap(files.receber);
      if (map) fd.append("receber_map", JSON.stringify(map));
    }

    const res = await fetch("/api/upload", { method: "POST", body: fd });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `Erro ${res.status}`);
    STATE = data;
    showDashboard();
    render();
    toast("Conciliação automática concluída.");
  } catch (e) {
    const el = $("uploadErr");
    el.textContent = "Falha ao processar: " + e.message;
    el.classList.add("show");
  } finally {
    btn.disabled = !files.ofx;
    btn.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M17 1l4 4-4 4"/><path d="M3 11V9a4 4 0 0 1 4-4h14"/><path d="M7 23l-4-4 4-4"/><path d="M21 13v2a4 4 0 0 1-4 4H3"/></svg> Conciliar';
  }
});

/* ------------------------- mapeamento manual de colunas -------------------- */
const MAP_FIELDS = [
  { f: "date", label: "Data (pagamento/recebimento)", req: true },
  { f: "amount", label: "Valor", req: true },
  { f: "doc_id", label: "Documento / NSU", req: false },
  { f: "description", label: "Histórico / Descrição", req: false },
  { f: "party", label: "Fornecedor / Cliente", req: false },
  { f: "document_ref", label: "CNPJ / CPF", req: false },
];
let mapResolver = null;

/* Consulta o backend; só abre o modal se faltar data/valor. Retorna o mapa (ou null). */
async function ensureColumnMap(file) {
  const fd = new FormData();
  fd.append("arquivo", file);
  const res = await fetch("/api/erp/inspect", { method: "POST", body: fd });
  const info = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(info.detail || "Falha ao ler o arquivo do ERP.");
  if (!info.missing_required || !info.missing_required.length) return null;
  return await promptColumnMap(file.name, info);
}

function promptColumnMap(fileName, info) {
  return new Promise((resolve, reject) => {
    mapResolver = { resolve, reject };
    $("mapFileName").textContent = fileName;
    const headers = info.headers || [];
    const auto = info.auto_map || {};
    $("mapFields").innerHTML = MAP_FIELDS.map((d) => {
      const cur = auto[d.f] || "";
      const opts = [`<option value="">— ${d.req ? "selecione" : "não usar"} —</option>`]
        .concat(headers.map((h) => `<option value="${esc(h)}" ${h === cur ? "selected" : ""}>${esc(h)}</option>`)).join("");
      return `<label style="font-size:12.5px;color:#3A4A5C;font-weight:600;display:flex;flex-direction:column;gap:5px">
        ${esc(d.label)}${d.req ? ' <span style="color:var(--red)">*</span>' : ''}
        <select data-mapfield="${d.f}">${opts}</select></label>`;
    }).join("");
    $("mapModal").classList.add("show");
  });
}
$("btnMapConfirm").addEventListener("click", () => {
  const map = {};
  $("mapFields").querySelectorAll("[data-mapfield]").forEach((sel) => { if (sel.value) map[sel.dataset.mapfield] = sel.value; });
  if (!map.date || !map.amount) { toast("Selecione as colunas de Data e Valor.", true); return; }
  $("mapModal").classList.remove("show");
  if (mapResolver) { mapResolver.resolve(map); mapResolver = null; }
});
function cancelMap() {
  $("mapModal").classList.remove("show");
  if (mapResolver) { mapResolver.reject(new Error("Mapeamento de colunas cancelado.")); mapResolver = null; }
}
$("btnMapCancel").addEventListener("click", cancelMap);
$("mapModal").addEventListener("click", (e) => { if (e.target === $("mapModal")) cancelMap(); });

function showDashboard() {
  $("uploadScreen").classList.add("hidden");
  $("dashboard").classList.remove("hidden");
}
function showUpload() {
  $("dashboard").classList.add("hidden");
  $("uploadScreen").classList.remove("hidden");
}

/* ------------------------------------------------------------- render */
function render() {
  if (!STATE) return;
  renderAnchors();
  renderKpis();
  renderPending();
  renderSuggestions();
  renderReconciled();
  renderAudit();
  renderCounts();
  updateMatchBar();
}

function renderAnchors() {
  const s = STATE.summary;
  const strip = $("anchorStrip");
  if (s.closing_balance === undefined) { strip.innerHTML = ""; return; }
  const dup = s.duplicate_fitids_count || 0;
  const check = dup
    ? `<div class="lock" style="color:var(--red)" title="FITIDs repetidos: ${esc((s.duplicate_fitids||[]).join(', '))}">
         <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/><line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/></svg>
         ${dup} FITID(s) duplicado(s)
       </div>`
    : `<div class="lock" style="color:var(--green)">
         <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/><path d="M22 4L12 14.01l-3-3"/></svg>
         saldo consistente
       </div>`;
  strip.innerHTML = `
    <div class="a"><span>Saldo Inicial (derivado)</span><b>${fmtMoney(s.opening_balance)}</b></div>
    <div class="a"><span>+ Créditos</span><b class="pos" style="color:var(--green)">${fmtMoney(s.sum_credits)}</b></div>
    <div class="a"><span>− Débitos</span><b style="color:var(--red)">${fmtMoney(s.sum_debits)}</b></div>
    <div class="a"><span>= Saldo Final — âncora OFX</span><b>${fmtMoney(s.closing_balance)}</b></div>
    <div class="a"><span>Data do saldo</span><b>${fmtDate(s.closing_balance_date)}</b></div>
    ${check}`;
}

function renderKpis() {
  const s = STATE.summary;
  const cards = [
    { label: "Transações (banco)", value: s.total_bank_transactions, sub: `${s.total_erp_entries} títulos no ERP` },
    { label: "Conciliado automático", value: `${s.pct_auto_reconciled}%`, sub: `${s.auto_reconciled_count} de ${s.total_bank_transactions} lançamentos`, bar: s.pct_auto_reconciled },
    { label: "Conciliado total", value: `${s.pct_settled}%`, sub: `${s.settled_bank_count} baixados (inc. tarifas)`, bar: s.pct_settled },
    { label: "Pendente banco", value: fmtMoney(s.pending_bank_value), neg: s.pending_bank_value < 0, sub: `${s.pending_bank_count} lançamento(s)` },
    { label: "Pendente ERP", value: fmtMoney(s.pending_erp_value), neg: s.pending_erp_value < 0, sub: `${s.pending_erp_count} título(s)` },
  ];
  $("kpiGrid").innerHTML = cards.map((c) => `
    <div class="kpi-card">
      <div class="label">${c.label}</div>
      <div class="value ${c.neg ? "neg" : ""}">${c.value}</div>
      <div class="sub">${c.sub}</div>
      ${c.bar !== undefined ? `<div class="bar"><i style="width:${Math.min(c.bar, 100)}%"></i></div>` : ""}
    </div>`).join("");
}

/* ---- pendencias (split screen) ---- */
function bankRowHtml(t) {
  const selected = selBank === t.id;
  return `<div class="row ${selected ? "sel" : ""}" data-bank="${t.id}">
    <input type="radio" class="chk" name="bankSel" ${selected ? "checked" : ""} data-bank="${t.id}">
    <div class="main">
      <div class="desc">${esc(t.memo) || "(sem histórico)"}</div>
      <div class="meta"><span>${fmtDate(t.date)}</span><span>${esc(t.trn_type || "")}</span><span>FITID ${esc(t.fitid)}</span></div>
    </div>
    <div class="amt ${amtClass(t.amount)}">${fmtMoney(t.amount)}</div>
    <button class="btn-warn btn-sm fee-btn" data-fee="${t.id}" title="Baixar como tarifa/despesa">Tarifa</button>
  </div>`;
}
function erpRowHtml(e) {
  const selected = selErp.has(e.id);
  return `<div class="row ${selected ? "sel" : ""}" data-erp="${e.id}">
    <input type="checkbox" class="chk" ${selected ? "checked" : ""} data-erp="${e.id}">
    <div class="main">
      <div class="desc">${esc(e.party) || esc(e.description) || "(sem descrição)"}</div>
      <div class="meta"><span>${fmtDate(e.date)}</span><span>${esc(e.kind)}</span><span>Doc ${esc(e.doc_id) || "—"}</span></div>
    </div>
    <div class="amt ${amtClass(e.amount)}">${fmtMoney(e.amount)}</div>
  </div>`;
}

function renderPending() {
  const bankFilter = ($("searchBank").value || "").toLowerCase();
  const erpFilter = ($("searchErp").value || "").toLowerCase();

  const banks = STATE.pending_bank.filter((t) =>
    !bankFilter || (t.memo || "").toLowerCase().includes(bankFilter) || String(t.amount).includes(bankFilter));
  const erps = STATE.pending_erp.filter((e) =>
    !erpFilter || (e.party || "").toLowerCase().includes(erpFilter) ||
    (e.description || "").toLowerCase().includes(erpFilter) || String(e.amount).includes(erpFilter));

  $("pendBankCnt").textContent = `${STATE.pending_bank.length} pendente(s)`;
  $("pendErpCnt").textContent = `${STATE.pending_erp.length} pendente(s)`;

  $("pendBankRows").innerHTML = banks.length
    ? banks.map(bankRowHtml).join("")
    : `<div class="empty">Nenhum lançamento do banco pendente. 🎉</div>`;
  $("pendErpRows").innerHTML = erps.length
    ? erps.map(erpRowHtml).join("")
    : `<div class="empty">Nenhum título do ERP pendente.</div>`;

  // wire bank rows
  $("pendBankRows").querySelectorAll("[data-bank]").forEach((row) => {
    if (row.tagName === "INPUT") return;
    row.addEventListener("click", (ev) => {
      if (ev.target.dataset.fee) return;
      const id = row.dataset.bank;
      selBank = selBank === id ? null : id;
      renderPending(); updateMatchBar();
    });
  });
  $("pendBankRows").querySelectorAll("[data-fee]").forEach((btn) => {
    btn.addEventListener("click", (ev) => { ev.stopPropagation(); openFeeModal(btn.dataset.fee); });
  });
  // wire erp rows
  $("pendErpRows").querySelectorAll(".row[data-erp]").forEach((row) => {
    row.addEventListener("click", () => {
      const id = row.dataset.erp;
      if (selErp.has(id)) selErp.delete(id); else selErp.add(id);
      renderPending(); updateMatchBar();
    });
  });
}

function updateMatchBar() {
  const info = $("matchInfo");
  const btn = $("btnConfirmMatch");
  if (!selBank && selErp.size === 0) {
    info.textContent = "Selecione 1 lançamento do banco e 1 ou mais títulos do ERP para conciliar.";
    btn.disabled = true;
    return;
  }
  const bank = selBank ? STATE.bank_by_id[selBank] : null;
  const erpSel = [...selErp].map((id) => STATE.erp_by_id[id]).filter(Boolean);
  const bankVal = bank ? bank.amount : 0;
  const erpVal = erpSel.reduce((a, e) => a + e.amount, 0);
  const diff = Math.round((bankVal - erpVal) * 100) / 100;

  let msg = `Banco: <b>${bank ? fmtMoney(bankVal) : "—"}</b> · ERP (${erpSel.length}): <b>${fmtMoney(erpVal)}</b>`;
  if (bank && erpSel.length) {
    msg += diff === 0
      ? ` · <b style="color:var(--green)">valores batem</b>`
      : ` · <span class="warn">diferença ${fmtMoney(diff)}</span>`;
  }
  info.innerHTML = msg;
  btn.disabled = !(selBank && selErp.size > 0);
}

$("btnClearSel").addEventListener("click", () => { selBank = null; selErp.clear(); renderPending(); updateMatchBar(); });

$("btnConfirmMatch").addEventListener("click", async () => {
  if (!selBank || selErp.size === 0) return;
  try {
    STATE = await api("POST", "/api/match/manual", { bank_ids: [selBank], erp_ids: [...selErp], user: op() });
    selBank = null; selErp.clear();
    render();
    toast("Conciliação manual registrada.");
  } catch (e) { toast(e.message, true); }
});

/* ---- sugestoes ---- */
function tierBadge(tier, rule) {
  const cls = { 1: "b-tier1", 2: "b-tier2", 3: "b-tier3", 4: "b-tier4" }[tier] || "b-conf";
  return `<span class="badge ${cls}">Tier ${tier} · ${esc(rule)}</span>`;
}
function renderSuggestions() {
  const sugs = STATE.matches.filter((m) => m.status === "SUGGESTED");
  if (!sugs.length) {
    $("sugList").innerHTML = `<div class="empty">Nenhuma sugestão pendente.<br>As sugestões (Tier 3 e 4) aparecem aqui para você confirmar ou rejeitar.</div>`;
    return;
  }
  $("sugList").innerHTML = sugs.map((m) => {
    const banks = m.bank_ids.map((b) => STATE.bank_by_id[b]);
    const erps = m.erp_ids.map((e) => STATE.erp_by_id[e]);
    const bankDesc = banks.map((b) => `${esc(b.memo)} (${fmtMoney(b.amount)})`).join(", ");
    const erpDesc = erps.map((e) => `${esc(e.party || e.description)} (${fmtMoney(e.amount)})`).join(" + ");
    return `<div class="item">
      <div class="grow">
        <div class="line1">${tierBadge(m.tier, m.rule_name)}<span class="badge b-conf">${Math.round(m.confidence * 100)}%</span></div>
        <div class="line2"><b>Banco:</b> ${bankDesc} &nbsp;·&nbsp; <b>ERP:</b> ${erpDesc}</div>
        <div class="line2" style="margin-top:2px;font-style:italic">${esc(m.reason)}</div>
      </div>
      <div class="actions">
        <button class="btn-ok btn-sm" data-confirm="${m.id}">Confirmar</button>
        <button class="btn-gho btn-sm" data-reject="${m.id}">Rejeitar</button>
      </div>
    </div>`;
  }).join("");

  $("sugList").querySelectorAll("[data-confirm]").forEach((b) =>
    b.addEventListener("click", () => actMatch("confirm", b.dataset.confirm)));
  $("sugList").querySelectorAll("[data-reject]").forEach((b) =>
    b.addEventListener("click", () => actMatch("reject", b.dataset.reject)));
}
async function actMatch(action, id) {
  try {
    STATE = await api("POST", `/api/match/${id}/${action}`, { user: op() });
    render();
    toast(action === "confirm" ? "Sugestão confirmada." : "Sugestão rejeitada.");
  } catch (e) { toast(e.message, true); }
}

/* ---- conciliados (settled + tarifas) ---- */
function renderReconciled() {
  const settled = STATE.matches.filter((m) => ["AUTO", "CONFIRMED", "MANUAL"].includes(m.status));
  const fees = STATE.bank_fees;
  if (!settled.length && !fees.length) {
    $("concList").innerHTML = `<div class="empty">Nada conciliado ainda.</div>`;
    return;
  }
  const statusBadge = (m) => {
    if (m.status === "AUTO") return `<span class="badge b-auto">Automático</span>`;
    return `<span class="badge b-manual">Manual</span>`;
  };
  let html = settled.map((m) => {
    const banks = m.bank_ids.map((b) => STATE.bank_by_id[b]);
    const erps = m.erp_ids.map((e) => STATE.erp_by_id[e]);
    const val = banks.reduce((a, b) => a + b.amount, 0);
    const rule = m.tier ? `Tier ${m.tier} · ${esc(m.rule_name)}` : "Manual";
    const erpDesc = erps.map((e) => esc(e.party || e.description || e.doc_id)).join(" + ");
    return `<div class="item">
      <div class="grow">
        <div class="line1">${statusBadge(m)}<span style="font-weight:600">${esc(banks.map(b=>b.memo).join(", "))}</span></div>
        <div class="line2">${rule} &nbsp;·&nbsp; ERP: ${erpDesc} ${m.user ? "· por " + esc(m.user) : ""}${m.delta_value ? ` · dif. ${fmtMoney(m.delta_value)}` : ""}</div>
      </div>
      <div class="amt ${amtClass(val)}">${fmtMoney(val)}</div>
    </div>`;
  }).join("");
  html += fees.map((f) => {
    const t = STATE.bank_by_id[f.bank_id];
    return `<div class="item">
      <div class="grow">
        <div class="line1"><span class="badge b-fee">Tarifa Bancária</span><span style="font-weight:600">${esc(t.memo)}</span></div>
        <div class="line2">${esc(f.category)}${f.detail ? " · " + esc(f.detail) : ""} · por ${esc(f.user)}</div>
      </div>
      <button class="btn-gho btn-sm" data-undofee="${f.id}">Desfazer</button>
      <div class="amt ${amtClass(t.amount)}">${fmtMoney(t.amount)}</div>
    </div>`;
  }).join("");
  $("concList").innerHTML = html;

  $("concList").querySelectorAll("[data-undofee]").forEach((b) =>
    b.addEventListener("click", async () => {
      try {
        STATE = await api("DELETE", `/api/bank-fee/${b.dataset.undofee}?user=${encodeURIComponent(op())}`);
        render(); toast("Baixa de tarifa desfeita.");
      } catch (e) { toast(e.message, true); }
    }));
}

/* ---- auditoria ---- */
function renderAudit() {
  const rows = STATE.audit;
  if (!rows.length) { $("auditBody").innerHTML = `<tr><td colspan="6" style="text-align:center;color:#93A2B8;padding:30px">Sem registros ainda.</td></tr>`; return; }
  $("auditBody").innerHTML = rows.map((a) => `<tr>
    <td style="white-space:nowrap">${esc(a.timestamp.replace("T", " ").replace("+00:00", ""))}</td>
    <td>${esc(a.user)}</td>
    <td>${esc(a.action)}</td>
    <td>${esc(a.match_type)}</td>
    <td class="${amtClass(a.amount)}" style="font-weight:600;font-variant-numeric:tabular-nums">${fmtMoney(a.amount)}</td>
    <td>${esc(a.detail)}</td>
  </tr>`).join("");
}

function renderCounts() {
  const s = STATE.summary;
  $("cnt-pend").textContent = s.pending_bank_count + s.pending_erp_count;
  $("cnt-sug").textContent = s.suggestions_count;
  $("cnt-conc").textContent = STATE.matches.filter((m) => ["AUTO", "CONFIRMED", "MANUAL"].includes(m.status)).length + STATE.bank_fees.length;
  $("cnt-audit").textContent = STATE.audit.length;
}

/* ------------------------------------------------------------- tabs */
document.querySelectorAll("nav.tabs button[data-tab]").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll("nav.tabs button[data-tab]").forEach((b) => b.classList.remove("active"));
    document.querySelectorAll(".panel").forEach((p) => p.classList.remove("active"));
    btn.classList.add("active");
    $(`panel-${btn.dataset.tab}`).classList.add("active");
  });
});

$("searchBank").addEventListener("input", renderPending);
$("searchErp").addEventListener("input", renderPending);

/* ------------------------------------------------------------- modal tarifa */
function openFeeModal(bankId) {
  feeTargetId = bankId;
  const t = STATE.bank_by_id[bankId];
  $("feeTarget").innerHTML = `<b>${esc(t.memo)}</b><br>${fmtDate(t.date)} · ${fmtMoney(t.amount)} · FITID ${esc(t.fitid)}`;
  $("feeDetail").value = "";
  $("feeModal").classList.add("show");
}
function closeFeeModal() { $("feeModal").classList.remove("show"); feeTargetId = null; }
$("btnFeeCancel").addEventListener("click", closeFeeModal);
$("feeModal").addEventListener("click", (e) => { if (e.target === $("feeModal")) closeFeeModal(); });
$("btnFeeConfirm").addEventListener("click", async () => {
  if (!feeTargetId) return;
  try {
    STATE = await api("POST", "/api/bank-fee", {
      bank_id: feeTargetId, category: $("feeCategory").value, detail: $("feeDetail").value.trim(), user: op(),
    });
    closeFeeModal();
    if (selBank === feeTargetId) selBank = null;
    render();
    toast("Despesa bancária baixada.");
  } catch (e) { toast(e.message, true); }
});

/* ------------------------------------------------------------- salvar / abrir */
$("btnSaveProject").addEventListener("click", () => { window.location.href = "/api/save?user=" + encodeURIComponent(op()); });

$("btnOpenProject").addEventListener("click", () => $("fileProject").click());
$("fileProject").addEventListener("change", async (ev) => {
  const f = ev.target.files[0];
  if (!f) return;
  const fd = new FormData();
  fd.append("projeto", f);
  try {
    const res = await fetch("/api/load", { method: "POST", body: fd });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || `Erro ${res.status}`);
    STATE = data; selBank = null; selErp.clear();
    showDashboard(); render();
    toast("Projeto aberto.");
  } catch (e) {
    const el = $("uploadErr"); el.textContent = "Falha ao abrir projeto: " + e.message; el.classList.add("show");
  } finally { ev.target.value = ""; }
});

/* ------------------------------------------------------------- export / novo */
$("btnExportXlsx").addEventListener("click", () => { window.location.href = "/api/export?fmt=xlsx"; });
$("btnExportCsv").addEventListener("click", () => { window.location.href = "/api/export?fmt=csv"; });
$("btnNewRecon").addEventListener("click", async () => {
  if (!confirm("Iniciar nova conciliação? Os dados atuais em memória serão descartados.")) return;
  try { await api("POST", "/api/reset"); } catch (e) { /* ignore */ }
  STATE = null; selBank = null; selErp.clear();
  files.ofx = files.pagar = files.receber = null;
  ["ofx", "pagar", "receber"].forEach((k) => {
    $(`file-${k}`).value = ""; $(`drop-${k}`).classList.remove("has-file");
  });
  $("name-ofx").textContent = "Clique para selecionar o arquivo .ofx";
  $("name-pagar").textContent = "Saídas — serão tratadas como valores negativos";
  $("name-receber").textContent = "Entradas — serão tratadas como valores positivos";
  $("btnConciliar").disabled = true;
  showUpload();
});

/* --------------------------------------------------- restaurar sessao ativa */
(async function boot() {
  try {
    const data = await api("GET", "/api/state");
    if (data.summary && data.summary.total_bank_transactions > 0) {
      STATE = data; showDashboard(); render();
    }
  } catch (e) { /* servidor recem-iniciado, comeca no upload */ }
})();
