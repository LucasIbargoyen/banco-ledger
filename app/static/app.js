(() => {
  "use strict";

  const STORAGE_KEY = "banco_ledger_api_key";
  const ACCOUNTS_LIMIT = 15;
  const ENTRIES_LIMIT = 10;

  const state = {
    apiKey: sessionStorage.getItem(STORAGE_KEY) || "",
    accountsOffset: 0,
    accountsTotal: 0,
    selectedAccount: null,
    entryType: "CREDIT",
    entriesOffset: 0,
    entriesTotal: 0,
    lastSubmittedEntry: null,
  };

  /* ── DOM refs ─────────────────────────────────────────────── */
  const $ = (id) => document.getElementById(id);

  const el = {
    healthPill: $("health-pill"),
    authForm: $("auth-form"),
    apiKeyInput: $("api-key-input"),
    toggleKeyBtn: $("toggle-key-btn"),
    authBanner: $("auth-banner"),

    createAccountForm: $("create-account-form"),
    customerNameInput: $("customer-name-input"),
    accountFeedback: $("account-feedback"),

    refreshAccountsBtn: $("refresh-accounts-btn"),
    lookupAccountForm: $("lookup-account-form"),
    lookupAccountInput: $("lookup-account-input"),
    accountsEmpty: $("accounts-empty"),
    accountsList: $("accounts-list"),
    accountsPagination: $("accounts-pagination"),
    accountsPrevBtn: $("accounts-prev-btn"),
    accountsNextBtn: $("accounts-next-btn"),
    accountsPageInfo: $("accounts-page-info"),

    noAccountSelected: $("no-account-selected"),
    accountWorkspace: $("account-workspace"),
    selectedAccountName: $("selected-account-name"),
    selectedAccountId: $("selected-account-id"),
    copyAccountIdBtn: $("copy-account-id-btn"),
    selectedAccountCreated: $("selected-account-created"),

    balanceModeLabel: $("balance-mode-label"),
    balanceBrl: $("balance-brl"),
    balanceCents: $("balance-cents"),
    historicalBalanceForm: $("historical-balance-form"),
    balanceAtInput: $("balance-at-input"),
    resetBalanceBtn: $("reset-balance-btn"),
    balanceAsOf: $("balance-as-of"),

    entryForm: $("entry-form"),
    typeCreditBtn: $("type-credit-btn"),
    typeDebitBtn: $("type-debit-btn"),
    entryAmountInput: $("entry-amount-input"),
    amountCentsPreview: $("amount-cents-preview"),
    entryDescriptionInput: $("entry-description-input"),
    entryIdempotencyInput: $("entry-idempotency-input"),
    regenKeyBtn: $("regen-key-btn"),
    replayLastBtn: $("replay-last-btn"),
    entryFeedback: $("entry-feedback"),

    refreshEntriesBtn: $("refresh-entries-btn"),
    entriesEmpty: $("entries-empty"),
    entriesTableWrap: $("entries-table-wrap"),
    entriesTbody: $("entries-tbody"),
    entriesPagination: $("entries-pagination"),
    entriesPrevBtn: $("entries-prev-btn"),
    entriesNextBtn: $("entries-next-btn"),
    entriesPageInfo: $("entries-page-info"),
  };

  /* ── Helpers ──────────────────────────────────────────────── */

  function genKey() {
    if (crypto.randomUUID) return "ui-" + crypto.randomUUID();
    return "ui-" + Date.now() + "-" + Math.floor(Math.random() * 1e5);
  }

  function fmtBrl(cents) {
    const sign = cents < 0 ? "- " : "";
    const abs = Math.abs(cents);
    const reais = Math.floor(abs / 100).toLocaleString("pt-BR");
    const frac = String(abs % 100).padStart(2, "0");
    return sign + "R$ " + reais + "," + frac;
  }

  function fmtDate(iso) {
    const d = new Date(iso);
    return isNaN(d) ? iso : d.toLocaleString("pt-BR", { dateStyle: "short", timeStyle: "medium" });
  }

  function parseCents(raw) {
    let s = raw.trim().replace(/\s/g, "").replace(/^R\$/i, "");
    if (!s) return null;
    // Handle Brazilian format: 1.000,50 → 1000.50
    if (s.includes(",") && s.includes(".")) s = s.replace(/\./g, "").replace(",", ".");
    else if (s.includes(",")) s = s.replace(",", ".");
    if (!/^\d+(\.\d{1,2})?$/.test(s)) return null;
    const [whole, frac = ""] = s.split(".");
    const cents = Number(whole) * 100 + Number(frac.padEnd(2, "0"));
    return cents > 0 && Number.isSafeInteger(cents) ? cents : null;
  }

  function show(target, kind, text) {
    target.className = "feedback feedback-" + kind;
    target.textContent = text;
  }

  function hide(target) {
    target.className = "feedback hidden";
    target.textContent = "";
  }

  function errMsg(data, fallback) {
    if (!data || typeof data !== "object") return fallback;
    let msg = fallback;
    if (typeof data.detail === "string") msg = data.detail;
    else if (Array.isArray(data.detail) && data.detail.length)
      msg = data.detail.map((e) => e.msg || "Valor inválido").join("; ");
    if (data.request_id && data.request_id !== "-") msg += " (request_id: " + data.request_id + ")";
    return msg;
  }

  async function api(path, opts = {}) {
    const h = new Headers(opts.headers || {});
    if (state.apiKey) h.set("X-API-Key", state.apiKey);
    if (opts.body && !h.has("Content-Type")) h.set("Content-Type", "application/json");
    const res = await fetch(path, { ...opts, headers: h });
    const ct = res.headers.get("content-type") || "";
    const data = ct.includes("json") ? await res.json() : null;
    return { res, data };
  }

  /* ── Health ───────────────────────────────────────────────── */

  async function checkHealth() {
    try {
      const { res, data } = await api("/ready");
      if (res.ok && data?.status === "ready") {
        el.healthPill.className = "status-pill status-ok";
        el.healthPill.textContent = "API & Postgres online";
      } else {
        el.healthPill.className = "status-pill status-err";
        el.healthPill.textContent = "Banco indisponível";
      }
    } catch {
      el.healthPill.className = "status-pill status-err";
      el.healthPill.textContent = "Sem conexão com API";
    }
  }

  /* ── Auth banner ──────────────────────────────────────────── */

  function syncBanner() {
    el.authBanner.classList.toggle("hidden", !!state.apiKey);
  }

  /* ── Accounts list ────────────────────────────────────────── */

  async function loadAccounts() {
    if (!state.apiKey) { syncBanner(); return; }
    const { res, data } = await api("/accounts?limit=" + ACCOUNTS_LIMIT + "&offset=" + state.accountsOffset);
    if (!res.ok) {
      if (res.status === 401) {
        el.authBanner.classList.remove("hidden");
        show(el.accountFeedback, "error", "API Key inválida ou ausente.");
      } else {
        show(el.accountFeedback, "error", errMsg(data, "Erro ao carregar contas."));
      }
      return;
    }
    el.authBanner.classList.add("hidden");
    state.accountsTotal = data.total;
    renderAccounts(data.items);
  }

  function renderAccounts(list) {
    el.accountsList.replaceChildren();
    if (!list.length) {
      el.accountsEmpty.classList.remove("hidden");
      el.accountsPagination.classList.add("hidden");
      return;
    }
    el.accountsEmpty.classList.add("hidden");

    for (const acc of list) {
      const li = document.createElement("li");
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "account-item" + (state.selectedAccount?.id === acc.id ? " selected" : "");

      const name = document.createElement("span");
      name.className = "account-item-name";
      name.textContent = acc.customer_name;

      const meta = document.createElement("div");
      meta.className = "account-item-meta";
      const shortId = document.createElement("span");
      shortId.className = "mono";
      shortId.textContent = acc.id.slice(0, 8) + "...";
      const dt = document.createElement("span");
      dt.textContent = fmtDate(acc.created_at);
      meta.append(shortId, dt);

      btn.append(name, meta);
      btn.addEventListener("click", () => selectAccount(acc));
      li.append(btn);
      el.accountsList.append(li);
    }

    const pages = Math.max(1, Math.ceil(state.accountsTotal / ACCOUNTS_LIMIT));
    const page = Math.floor(state.accountsOffset / ACCOUNTS_LIMIT) + 1;
    el.accountsPagination.classList.toggle("hidden", state.accountsTotal <= ACCOUNTS_LIMIT);
    el.accountsPageInfo.textContent = "Página " + page + " de " + pages;
    el.accountsPrevBtn.disabled = state.accountsOffset === 0;
    el.accountsNextBtn.disabled = state.accountsOffset + ACCOUNTS_LIMIT >= state.accountsTotal;
  }

  /* ── Select account ───────────────────────────────────────── */

  async function selectAccount(acc) {
    state.selectedAccount = acc;
    state.entriesOffset = 0;
    state.lastSubmittedEntry = null;
    el.replayLastBtn.classList.add("hidden");
    el.balanceAtInput.value = "";
    hide(el.entryFeedback);

    el.noAccountSelected.classList.add("hidden");
    el.accountWorkspace.classList.remove("hidden");
    el.selectedAccountName.textContent = acc.customer_name;
    el.selectedAccountId.textContent = acc.id;
    el.selectedAccountCreated.textContent = "Criada em " + fmtDate(acc.created_at);

    el.entryIdempotencyInput.value = genKey();
    await loadAccounts();
    await Promise.all([loadBalance(null), loadEntries()]);
  }

  /* ── Balance ──────────────────────────────────────────────── */

  async function loadBalance(atIso) {
    if (!state.selectedAccount) return;
    const q = atIso ? "?at=" + encodeURIComponent(atIso) : "";
    const { res, data } = await api("/accounts/" + state.selectedAccount.id + "/balance" + q);
    if (!res.ok) {
      show(el.entryFeedback, "error", errMsg(data, "Erro ao consultar saldo."));
      return;
    }
    el.balanceModeLabel.textContent = atIso ? "Saldo histórico" : "Saldo atual";
    el.balanceBrl.textContent = fmtBrl(data.balance_cents);
    el.balanceCents.textContent = data.balance_cents.toLocaleString("pt-BR") + " centavos";
    el.balanceAsOf.textContent = "Posição em: " + fmtDate(data.as_of);
  }

  /* ── Entries list ─────────────────────────────────────────── */

  async function loadEntries() {
    if (!state.selectedAccount) return;
    const { res, data } = await api(
      "/accounts/" + state.selectedAccount.id + "/entries?limit=" + ENTRIES_LIMIT + "&offset=" + state.entriesOffset,
    );
    if (!res.ok) {
      show(el.entryFeedback, "error", errMsg(data, "Erro ao carregar extrato."));
      return;
    }
    state.entriesTotal = data.total;
    renderEntries(data.items);
  }

  function renderEntries(items) {
    el.entriesTbody.replaceChildren();
    if (!items.length) {
      el.entriesEmpty.classList.remove("hidden");
      el.entriesTableWrap.classList.add("hidden");
      el.entriesPagination.classList.add("hidden");
      return;
    }
    el.entriesEmpty.classList.add("hidden");
    el.entriesTableWrap.classList.remove("hidden");

    for (const item of items) {
      const tr = document.createElement("tr");
      const cr = item.entry_type === "CREDIT";

      const tdType = document.createElement("td");
      const badge = document.createElement("span");
      badge.className = "badge " + (cr ? "badge-credit" : "badge-debit");
      badge.textContent = cr ? "CRÉDITO" : "DÉBITO";
      tdType.append(badge);

      const tdAmt = document.createElement("td");
      tdAmt.className = "amount-cell " + (cr ? "amount-credit" : "amount-debit");
      tdAmt.textContent = (cr ? "+ " : "- ") + fmtBrl(item.amount_cents);

      const tdDesc = document.createElement("td");
      tdDesc.textContent = item.description || "—";

      const tdDate = document.createElement("td");
      tdDate.textContent = fmtDate(item.created_at);

      const tdKey = document.createElement("td");
      tdKey.className = "mono muted-text";
      tdKey.textContent = item.idempotency_key;

      tr.append(tdType, tdAmt, tdDesc, tdDate, tdKey);
      el.entriesTbody.append(tr);
    }

    const pages = Math.max(1, Math.ceil(state.entriesTotal / ENTRIES_LIMIT));
    const page = Math.floor(state.entriesOffset / ENTRIES_LIMIT) + 1;
    el.entriesPagination.classList.toggle("hidden", state.entriesTotal <= ENTRIES_LIMIT);
    el.entriesPageInfo.textContent = state.entriesTotal + " lançamento(s) · Página " + page + " de " + pages;
    el.entriesPrevBtn.disabled = state.entriesOffset === 0;
    el.entriesNextBtn.disabled = state.entriesOffset + ENTRIES_LIMIT >= state.entriesTotal;
  }

  /* ── Entry type toggle ────────────────────────────────────── */

  function setType(type) {
    state.entryType = type;
    el.typeCreditBtn.className = "seg-btn" + (type === "CREDIT" ? " active-credit" : "");
    el.typeDebitBtn.className = "seg-btn" + (type === "DEBIT" ? " active-debit" : "");
  }

  /* ── Submit entry ─────────────────────────────────────────── */

  async function submitEntry(accountId, key, payload) {
    const { res, data } = await api("/accounts/" + accountId + "/entries", {
      method: "POST",
      headers: { "Idempotency-Key": key },
      body: JSON.stringify(payload),
    });

    if (res.status === 201) {
      show(el.entryFeedback, "success",
        "Lançamento registrado (201 Created) · " + fmtBrl(data.amount_cents) + " · ID " + data.id.slice(0, 8) + "...");
      state.lastSubmittedEntry = { accountId, key, payload };
      el.replayLastBtn.classList.remove("hidden");
      el.entryIdempotencyInput.value = genKey();
      state.entriesOffset = 0;
      await Promise.all([loadBalance(null), loadEntries()]);
      return;
    }
    if (res.status === 200) {
      show(el.entryFeedback, "info",
        "Replay idempotente (200 OK): lançamento " + data.id.slice(0, 8) + "... retornado sem duplicação.");
      return;
    }
    if (res.status === 409) {
      show(el.entryFeedback, "warn",
        "Conflito de idempotência (409): " + errMsg(data, "Chave reutilizada com payload diferente."));
      return;
    }
    show(el.entryFeedback, "error",
      errMsg(data, "Falha ao registrar lançamento (HTTP " + res.status + ")."));
  }

  /* ── Event listeners ──────────────────────────────────────── */

  el.apiKeyInput.value = state.apiKey;
  el.entryIdempotencyInput.value = genKey();

  el.toggleKeyBtn.addEventListener("click", () => {
    const hidden = el.apiKeyInput.type === "password";
    el.apiKeyInput.type = hidden ? "text" : "password";
    el.toggleKeyBtn.textContent = hidden ? "Ocultar" : "Mostrar";
  });

  el.authForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    state.apiKey = el.apiKeyInput.value.trim();
    state.apiKey ? sessionStorage.setItem(STORAGE_KEY, state.apiKey) : sessionStorage.removeItem(STORAGE_KEY);
    hide(el.accountFeedback);
    state.accountsOffset = 0;
    await loadAccounts();
  });

  el.createAccountForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.apiKey) { syncBanner(); show(el.accountFeedback, "warn", "Conecte com a API Key primeiro."); return; }
    const name = el.customerNameInput.value.trim();
    if (!name) return;
    const { res, data } = await api("/accounts", { method: "POST", body: JSON.stringify({ customer_name: name }) });
    if (!res.ok) { show(el.accountFeedback, "error", errMsg(data, "Não foi possível criar a conta.")); return; }
    el.customerNameInput.value = "";
    show(el.accountFeedback, "success", "Conta criada para " + data.customer_name + ".");
    state.accountsOffset = 0;
    await selectAccount(data);
  });

  el.lookupAccountForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    const id = el.lookupAccountInput.value.trim();
    if (!id) return;
    const { res, data } = await api("/accounts/" + encodeURIComponent(id));
    if (!res.ok) { show(el.accountFeedback, "error", errMsg(data, "Conta não encontrada.")); return; }
    hide(el.accountFeedback);
    el.lookupAccountInput.value = "";
    await selectAccount(data);
  });

  el.refreshAccountsBtn.addEventListener("click", () => loadAccounts());
  el.accountsPrevBtn.addEventListener("click", () => { state.accountsOffset = Math.max(0, state.accountsOffset - ACCOUNTS_LIMIT); loadAccounts(); });
  el.accountsNextBtn.addEventListener("click", () => { state.accountsOffset += ACCOUNTS_LIMIT; loadAccounts(); });

  el.copyAccountIdBtn.addEventListener("click", async () => {
    if (!state.selectedAccount || !navigator.clipboard) return;
    await navigator.clipboard.writeText(state.selectedAccount.id);
    el.copyAccountIdBtn.textContent = "Copiado!";
    setTimeout(() => { el.copyAccountIdBtn.textContent = "Copiar ID"; }, 1200);
  });

  el.historicalBalanceForm.addEventListener("submit", (e) => {
    e.preventDefault();
    const raw = el.balanceAtInput.value;
    if (!raw) { loadBalance(null); return; }
    const d = new Date(raw);
    if (isNaN(d)) return;
    loadBalance(d.toISOString());
  });

  el.resetBalanceBtn.addEventListener("click", () => { el.balanceAtInput.value = ""; loadBalance(null); });

  el.typeCreditBtn.addEventListener("click", () => setType("CREDIT"));
  el.typeDebitBtn.addEventListener("click", () => setType("DEBIT"));

  el.entryAmountInput.addEventListener("input", () => {
    const c = parseCents(el.entryAmountInput.value);
    el.amountCentsPreview.textContent = c === null ? "Informe um valor válido (ex.: 50,00)" : c.toLocaleString("pt-BR") + " centavos";
  });

  el.regenKeyBtn.addEventListener("click", () => { el.entryIdempotencyInput.value = genKey(); });

  el.entryForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.selectedAccount) return;
    const cents = parseCents(el.entryAmountInput.value);
    if (cents === null) { show(el.entryFeedback, "error", "Valor inválido. Use formato em reais, ex.: 100,00."); return; }
    const key = el.entryIdempotencyInput.value.trim();
    if (!key) { show(el.entryFeedback, "error", "Idempotency-Key é obrigatória."); return; }
    const desc = el.entryDescriptionInput.value.trim() || null;
    await submitEntry(state.selectedAccount.id, key, { entry_type: state.entryType, amount_cents: cents, description: desc });
  });

  el.replayLastBtn.addEventListener("click", async () => {
    if (!state.lastSubmittedEntry) return;
    const { accountId, key, payload } = state.lastSubmittedEntry;
    await submitEntry(accountId, key, payload);
  });

  el.refreshEntriesBtn.addEventListener("click", () => loadEntries());
  el.entriesPrevBtn.addEventListener("click", () => { state.entriesOffset = Math.max(0, state.entriesOffset - ENTRIES_LIMIT); loadEntries(); });
  el.entriesNextBtn.addEventListener("click", () => { state.entriesOffset += ENTRIES_LIMIT; loadEntries(); });

  /* ── Boot ─────────────────────────────────────────────────── */
  checkHealth();
  syncBanner();
  if (state.apiKey) loadAccounts();
})();
