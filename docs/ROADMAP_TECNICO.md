# Roadmap Técnico — Conciliação Bancária

Plano de evolução da ferramenta para uso recorrente em produção. Cada fase é
independente e entrega valor sozinha; a ordem sugerida vai do maior impacto
imediato (confiabilidade com dados reais) para o mais estrutural (deploy,
integrações).

## Onde estamos hoje (baseline)

Já implementado e testado:

- ✅ Parsers de **OFX** (SGML/XML) e **ERP** (CSV/XLSX) com normalização determinística.
- ✅ Motor de matching em **4 camadas** (Exact, Temporal, Fuzzy, Combinatorial/subset-sum).
- ✅ Camada de orquestração (`ReconciliationSession`) com ações manuais e **log de auditoria**.
- ✅ Exportação **Excel/CSV** consolidada (abas Conciliação/Resumo/Auditoria).
- ✅ Duas interfaces: **FastAPI + HTML/CSS/JS** e **standalone** (arquivo único, offline, com XLSX embutido).
- ✅ **66 testes** automatizados (parsers, engine, session, export, API, feriados, saldo, persistência, mapeamento).
- ✅ **Feriados bancários nacionais** no cálculo de dias úteis (Tier 2/4) — fixos + móveis da Páscoa.
- ✅ **Validação de saldo**: aritmética da âncora exibida (inicial + créditos − débitos = final) e alerta de **FITID duplicado**.
- ✅ **Persistência**: salvar/abrir a conciliação como `.concil.json` (nas duas versões), com formato **compatível entre standalone e FastAPI**.
- ✅ **Override manual de colunas do ERP**: quando o auto-mapeamento não acha data/valor, a UI abre um modal para o operador apontar as colunas (em vez de dar erro).

Limitações conhecidas que o roadmap ataca:
- Estado do **servidor ainda em memória** (sessão única) — persistência é via arquivo `.concil.json`, sem banco/histórico.
- Feriados **estaduais/municipais** ainda fora (só nacionais).
- **Sem multiusuário / autenticação**.
- Match manual **não é reabrível** item a item (só reimportando).
- Fuzzy é uma aproximação de `token_set_ratio` (JS) — boa, mas não idêntica ao rapidfuzz.

---

## Fase 1 — Robustez com dados reais 🎯 (prioridade alta)

Objetivo: cair para perto de zero as falhas de importação com extratos/planilhas
de clientes diferentes.

| Ação | Detalhe | Esforço |
| :--- | :--- | :--- |
| **Override manual de colunas** | Se o auto-mapeamento não achar `data`/`valor`, abrir um seletor na UI para o operador apontar a coluna certa (em vez de erro). | M |
| **Calendário de feriados** | `business_days_between` considerar feriados nacionais (e agenda bancária). Config por ano. | M |
| **Mais dialetos de OFX** | Cobrir variações de bancos BR (encodings, `<CCSTMTRS>` de cartão, múltiplas contas no mesmo arquivo). | M |
| **Validação de saldo** | Conferir `saldo inicial + Σ transações = saldo final` e alertar divergência de parsing. | P |
| **Amostras de teste reais** | Banco de arquivos OFX/ERP anonimizados de vários bancos para regressão. | M |

Entregável: importação tolerante + aviso claro quando algo não encaixa.

---

## Fase 2 — Persistência e histórico (prioridade alta)

Objetivo: não perder trabalho e permitir retomar/rever conciliações.

| Ação | Detalhe | Esforço |
| :--- | :--- | :--- |
| **Salvar/abrir projeto** | Arquivo `.concil.json` (como o `.dre.json` do Gerador de DRE): serializa `ReconciliationSession` inteira. | M |
| **Persistência no servidor** | Trocar o dict em memória por SQLite (uma conciliação = um registro) para o modo FastAPI. | M |
| **Histórico por cliente/período** | Tela inicial listando conciliações anteriores (abrir, duplicar, excluir). | M |
| **Autosave no standalone** | Já há `localStorage`; adicionar export/import do projeto e múltiplas conciliações nomeadas. | P |

Entregável: fechar o app e voltar exatamente de onde parou; auditar meses passados.

---

## Fase 3 — Motor de matching (prioridade média)

Objetivo: aumentar a taxa de baixa automática e reduzir a fila de exceções.

| Ação | Detalhe | Esforço |
| :--- | :--- | :--- |
| **Parâmetros configuráveis na UI** | Janela de dias (Tier 2), tolerância de valor (Tier 3), limiar de similaridade — hoje fixos em `MatchingConfig`. | P |
| **Dicionário de apelidos** | Aprender “memo do banco → fornecedor/cliente” confirmado pelo operador e reusar nas próximas (Tier 3 fica muito mais forte). | M |
| **Tier 4 mais esperto** | Poda por data/valor antes do subset-sum; limitar combinações por heurística para lotes grandes de cartão. | M |
| **Explicabilidade** | Guardar, por sugestão, os candidatos descartados e o porquê (transparência de auditoria). | P |
| **Paridade fuzzy** | Alinhar o `token_set_ratio` do standalone (JS) com o rapidfuzz (Python) por meio de casos de teste compartilhados. | P |

Entregável: menos itens caindo na fila manual, com regras ajustáveis por cliente.

---

## Fase 4 — Multiusuário e deploy (prioridade média)

Objetivo: rodar como serviço para a equipe/clientes, não só localmente.

| Ação | Detalhe | Esforço |
| :--- | :--- | :--- |
| **Autenticação** | Login por usuário; o operador do log passa a vir da sessão autenticada. | M |
| **Sessões isoladas** | Cada usuário/conciliação com seu estado (hoje é sessão única por processo). | M |
| **Banco de dados** | Postgres/SQLite para projetos, usuários e trilha de auditoria. | M |
| **Containerização** | `Dockerfile` + `docker-compose` (app + banco); healthcheck. | P |
| **Deploy** | Publicar em um host (VPS/cloud) com HTTPS; variáveis de ambiente. | M |

Entregável: URL interna da Consulting Now onde a equipe concilia com login.

---

## Fase 5 — Empacotamento desktop (prioridade média/baixa)

Objetivo: entregar ao cliente um app que ele instala e usa sem depender de você.

| Opção | Prós | Contras | Esforço |
| :--- | :--- | :--- | :--- |
| **Standalone já pronto** | Zero instalação (duplo-clique) | Só OFX+CSV+XLSX, sem persistência de projeto multi | — (já existe) |
| **PyInstaller (FastAPI embarcado)** | Traz todo o backend Python; abre o navegador local | Executável grande | M |
| **Tauri / Electron** | App nativo com janela própria; empacota o front + backend | Mais setup de build | M/G |

Recomendação: manter o standalone para testes rápidos e, se houver demanda de
cliente, empacotar a versão FastAPI com PyInstaller.

---

## Fase 6 — Integrações (prioridade baixa / sob demanda)

Objetivo: eliminar o trabalho manual de exportar/importar arquivos.

| Ação | Detalhe | Esforço |
| :--- | :--- | :--- |
| **Open Finance / API de bancos** | Puxar extrato direto, sem OFX manual. | G |
| **Conectores de ERP** | Importar Contas a Pagar/Receber via API dos ERPs mais usados pelos clientes. | G |
| **Exportar baixas de volta ao ERP** | Gerar arquivo/lote de baixa para reimportar no ERP. | M |
| **Agendamento** | Rodar conciliação recorrente (ex.: diária) e mandar o resumo por e-mail. | M |

---

## Fase 7 — Segurança, auditoria e LGPD (transversal)

| Ação | Detalhe | Esforço |
| :--- | :--- | :--- |
| **Log imutável assinado** | Hash encadeado nas entradas de auditoria (detecta adulteração). | M |
| **Criptografia em repouso** | Proteger projetos salvos (dados financeiros de clientes). | M |
| **Retenção e expurgo** | Política de guarda/eliminação alinhada à LGPD. | P |
| **Controle de acesso** | Perfis (operador, revisor, admin) e trilha de quem exportou. | M |
| **Anonimização de amostras** | Pipeline para gerar dados de teste sem expor cliente. | P |

---

## Fase 8 — Qualidade e engenharia (contínuo)

| Ação | Detalhe | Esforço |
| :--- | :--- | :--- |
| **CI** | GitHub Actions rodando `pytest` a cada push/PR. | P |
| **Cobertura** | Medir e subir cobertura; casos de borda de datas/valores/OFX. | P |
| **Testes de UI** | Automatizar o fluxo do frontend (Playwright) — já usado para validação manual. | M |
| **Testes de contrato** | Garantir que standalone (JS) e servidor (Python) produzem o **mesmo resultado** para os mesmos arquivos. | M |
| **Lint/format** | `ruff`/`black` no Python; padronização do JS. | P |

---

## Sequência recomendada

```
Fase 1 (robustez)  →  Fase 2 (persistência)  →  Fase 8 (CI, em paralelo)
      →  Fase 3 (motor)  →  Fase 4 (multiusuário/deploy)
      →  Fase 7 (segurança)  →  Fase 5 (desktop)  →  Fase 6 (integrações)
```

Regra prática: **estabilizar com dados reais (1) e não perder trabalho (2)**
valem mais, no curto prazo, do que qualquer recurso novo. Deploy e integrações
só quando o uso recorrente justificar.

**Legenda de esforço:** P = pequeno (≤1 dia) · M = médio (2–5 dias) · G = grande (>1 semana).
