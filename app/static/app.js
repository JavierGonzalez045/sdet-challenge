/**
 * Banca en línea de Banco Cedro.
 * /login autentica y /transfers muestra productos, saldo y transferencias.
 * El token vive en sessionStorage. Cada envío lleva un Idempotency-Key nuevo.
 */
'use strict';

/** @returns {string|null} JWT de la sesión actual. */
function getToken() {
  return sessionStorage.getItem('access_token');
}

/** @param {string} token JWT a guardar. */
function saveToken(token) {
  sessionStorage.setItem('access_token', token);
}

/** @param {string} username Usuario autenticado. */
function saveUsername(username) {
  sessionStorage.setItem('username', username);
}

/** @returns {string} Usuario de la sesión o cadena vacía. */
function getUsername() {
  return sessionStorage.getItem('username') || '';
}

/** Cierra la sesión y vuelve al login. */
function logout() {
  sessionStorage.clear();
  window.location.href = '/login';
}

/** @returns {string} UUID v4 para Idempotency-Key. */
function generateUUID() {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16);
  });
}

/**
 * @param {string} url
 * @param {RequestInit} [options]
 * @returns {Promise<Response>}
 */
async function apiFetch(url, options = {}) {
  const token = getToken();
  const headers = { 'Content-Type': 'application/json', ...(options.headers || {}) };
  if (token) headers.Authorization = `Bearer ${token}`;
  return fetch(url, { ...options, headers });
}

/** @param {unknown} value */
function escapeHtml(value) {
  return String(value)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;');
}

/** @param {unknown} value Monto del API, sin separador de miles. */
function formatAmount(value) {
  const raw = String(value ?? '').trim();
  const negative = raw.startsWith('-');
  const unsigned = negative ? raw.slice(1) : raw;
  if (!/^\d+(\.\d+)?$/.test(unsigned)) return raw || '—';
  const [whole, fraction = ''] = unsigned.split('.');
  const cents = (fraction + '00').slice(0, 2);
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ',');
  return `${negative ? '-' : ''}${grouped}.${cents}`;
}

/** @param {string} currency */
function productName(currency) {
  if (currency === 'DOP') return 'Cuenta de ahorros';
  if (currency === 'USD') return 'Cuenta en dólares';
  return 'Cuenta';
}

/** @param {string} text */
function polishMessage(text) {
  const clean = String(text || '').replace(/^value error,\s*/i, '').trim();
  if (!clean) return '';
  const sentence = clean.charAt(0).toUpperCase() + clean.slice(1);
  return /[.!?]$/.test(sentence) ? sentence : `${sentence}.`;
}

/**
 * @param {string} field
 * @param {unknown} msg
 * @returns {string}
 */
function friendlyValidation(field, msg) {
  const raw = typeof msg === 'string' ? msg : '';
  const lower = raw.toLowerCase();
  if (field === 'amount' || lower.includes('monetario') || lower.includes('decimal')) {
    return 'Ingresa un monto válido con hasta dos decimales.';
  }
  if (lower.includes('at least 1') || lower.includes('field required') || lower.includes('missing')) {
    return 'Este dato es obligatorio.';
  }
  return polishMessage(raw);
}

/** Traduce errores de negocio del API a un mensaje de formulario. */
function humanizeBusinessDetail(detail) {
  const text = detail.toLowerCase();
  if (text.includes('misma cuenta')) {
    return 'La cuenta destino debe ser distinta a la cuenta origen.';
  }
  if (text.includes('monto fuera de rango')) {
    const range = detail.match(/\[([^,\]]+),\s*([^\]]+)\]/);
    if (!range) return 'El monto está fuera del rango permitido.';
    return `El monto debe estar entre ${formatAmount(range[1])} y ${formatAmount(range[2])}.`;
  }
  if (text.includes('currency') || text.includes('moneda')) {
    return 'La moneda debe coincidir con la de las cuentas.';
  }
  if (text.includes('saldo insuficiente')) {
    return 'La cuenta origen no tiene saldo suficiente para el monto y la comisión.';
  }
  if (text.includes('no existen')) {
    return 'No encontramos esa cuenta. Revisa el número e inténtalo de nuevo.';
  }
  if (text.includes('no pertenece')) {
    return 'Solo puedes transferir desde tus propias cuentas.';
  }
  return polishMessage(detail);
}

/** Convierte detail de FastAPI (texto, lista u objeto) en una frase. */
function formatApiDetail(detail) {
  if (typeof detail === 'string') return humanizeBusinessDetail(detail);
  if (Array.isArray(detail)) {
    const parts = detail.map((item) => {
      if (typeof item === 'string') return polishMessage(item);
      if (!item || typeof item !== 'object') return '';
      const loc = Array.isArray(item.loc) ? item.loc : [];
      const field = loc.length ? String(loc[loc.length - 1]) : '';
      return friendlyValidation(field, item.msg);
    }).filter(Boolean);
    if (parts.length) return parts.join(' ');
  }
  if (detail && typeof detail === 'object' && typeof detail.msg === 'string') {
    return friendlyValidation('', detail.msg);
  }
  return 'No pudimos completar la operación. Revisa los datos e inténtalo de nuevo.';
}

const FIELD_INPUT_IDS = {
  username: 'username',
  password: 'password',
  from_account: 'from-account',
  to_account: 'to-account',
  amount: 'amount',
  currency: 'currency',
};

/**
 * @param {HTMLElement} el
 * @param {string} message
 * @param {boolean} visible
 */
function setAlert(el, message, visible) {
  const msgEl = el.querySelector('[data-alert-message]');
  if (msgEl && message) msgEl.textContent = message;
  el.classList.toggle('is-visible', visible);
  if (visible) el.scrollIntoView({ block: 'start' });
}

/**
 * @param {HTMLButtonElement} btn
 * @param {boolean} loading
 * @param {string} label
 */
function setButtonLoading(btn, loading, label) {
  btn.disabled = loading;
  if (loading) {
    btn.innerHTML = '<span class="spinner" aria-hidden="true"></span> Procesando…';
    return;
  }
  btn.textContent = label;
}

/** @param {HTMLElement} input */
function clearFieldError(input) {
  input.classList.remove('is-invalid');
  input.removeAttribute('aria-invalid');
  const error = document.getElementById(`${input.id}-error`);
  if (!error) return;
  error.textContent = '';
  error.hidden = true;
}

/** @param {HTMLElement} input @param {string} message */
function showFieldError(input, message) {
  input.classList.add('is-invalid');
  input.setAttribute('aria-invalid', 'true');
  const error = document.getElementById(`${input.id}-error`);
  if (!error) return;
  error.textContent = message;
  error.hidden = false;
}

/** @param {unknown} detail */
function applyDetailToFields(detail) {
  if (!Array.isArray(detail)) return;
  detail.forEach((item) => {
    if (!item || typeof item !== 'object' || !Array.isArray(item.loc)) return;
    const key = String(item.loc[item.loc.length - 1]);
    const input = document.getElementById(FIELD_INPUT_IDS[key] || '');
    if (!input) return;
    showFieldError(input, friendlyValidation(key, item.msg));
  });
}

/** @param {string} isoString */
function formatDate(isoString) {
  if (!isoString) return '—';
  const date = new Date(isoString);
  if (Number.isNaN(date.getTime())) return isoString;
  return date.toLocaleString('es-DO', {
    day: '2-digit', month: '2-digit', year: 'numeric',
    hour: '2-digit', minute: '2-digit',
  });
}

function LoginController() {
  const form = document.getElementById('login-form');
  if (!form) return;
  if (getToken()) {
    window.location.href = '/transfers';
    return;
  }

  const usernameInput = document.getElementById('username');
  const passwordInput = document.getElementById('password');
  const loginBtn = document.getElementById('login-button');
  const errorAlert = document.getElementById('login-error');

  [usernameInput, passwordInput].forEach((input) => {
    input.addEventListener('input', () => {
      clearFieldError(input);
      setAlert(errorAlert, '', false);
    });
  });

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    clearFieldError(usernameInput);
    clearFieldError(passwordInput);
    setAlert(errorAlert, '', false);

    const missing = [];
    if (!usernameInput.value.trim()) missing.push([usernameInput, 'Ingresa tu usuario.']);
    if (!passwordInput.value) missing.push([passwordInput, 'Ingresa tu contraseña.']);
    if (missing.length) {
      missing.forEach(([input, message]) => showFieldError(input, message));
      setAlert(errorAlert, 'Revisa los campos marcados para continuar.', true);
      return;
    }

    setButtonLoading(loginBtn, true, 'Iniciar sesión');
    try {
      const response = await apiFetch('/api/v1/auth/login', {
        method: 'POST',
        body: JSON.stringify({
          username: usernameInput.value.trim(),
          password: passwordInput.value,
        }),
      });
      if (response.ok) {
        const data = await response.json();
        saveToken(data.access_token);
        saveUsername(data.username);
        window.location.href = '/transfers';
        return;
      }
      const err = await response.json().catch(() => ({}));
      applyDetailToFields(err.detail);
      const message = response.status === 401
        ? 'El usuario o la contraseña no son correctos.'
        : formatApiDetail(err.detail);
      setAlert(errorAlert, message, true);
    } catch (_err) {
      setAlert(errorAlert, 'No hay conexión con el banco. Inténtalo de nuevo.', true);
    } finally {
      setButtonLoading(loginBtn, false, 'Iniciar sesión');
    }
  });
}

function TransfersController() {
  const transferForm = document.getElementById('transfer-form');
  if (!transferForm) return;
  if (!getToken()) {
    window.location.href = '/login';
    return;
  }

  const fromAccountSelect = document.getElementById('from-account');
  const toAccountInput = document.getElementById('to-account');
  const amountInput = document.getElementById('amount');
  const currencySelect = document.getElementById('currency');
  const submitBtn = document.getElementById('submit-transfer');
  const successToast = document.getElementById('success-toast');
  const errorToast = document.getElementById('error-toast');
  const balanceDisplay = document.getElementById('balance-display');
  const balanceCurrency = document.getElementById('balance-currency');
  const balanceAccountId = document.getElementById('balance-account-id');
  const productNameEl = document.getElementById('selected-product-name');
  const productList = document.getElementById('product-list');
  const greeting = document.getElementById('portal-greeting');
  const topbarUsername = document.getElementById('topbar-username');
  const logoutBtn = document.getElementById('logout-button');
  let accountsCache = [];

  topbarUsername.textContent = getUsername();
  greeting.textContent = getUsername() ? `Hola, ${getUsername()}` : 'Mis productos';
  logoutBtn.addEventListener('click', logout);

  function clearTransferErrors() {
    [fromAccountSelect, toAccountInput, amountInput, currencySelect].forEach(clearFieldError);
    setAlert(errorToast, '', false);
    setAlert(successToast, '', false);
  }

  [fromAccountSelect, toAccountInput, amountInput, currencySelect].forEach((input) => {
    const eventName = input.tagName === 'SELECT' ? 'change' : 'input';
    input.addEventListener(eventName, () => clearFieldError(input));
  });

  function markSelectedProduct(accountId) {
    productList.querySelectorAll('.product-card').forEach((card) => {
      const selected = card.getAttribute('data-account-id') === accountId;
      card.classList.toggle('is-selected', selected);
      card.setAttribute('aria-pressed', selected ? 'true' : 'false');
    });
  }

  function renderProducts(selectedId) {
    if (!accountsCache.length) {
      productList.innerHTML = '<p class="product-grid__empty">No tienes productos activos.</p>';
      return;
    }
    productList.innerHTML = accountsCache.map((account) => {
      const selected = account.account_id === selectedId;
      return `
        <button type="button" class="product-card${selected ? ' is-selected' : ''}"
          data-testid="product-card" data-account-id="${escapeHtml(account.account_id)}"
          aria-pressed="${selected ? 'true' : 'false'}">
          <span class="product-card__top">
            <span class="product-card__currency">${escapeHtml(account.currency)}</span>
            <span class="product-card__state">Seleccionada</span>
          </span>
          <span class="product-card__name">${escapeHtml(productName(account.currency))}</span>
          <span class="product-card__id">${escapeHtml(account.account_id)}</span>
          <span class="product-card__amount">${escapeHtml(formatAmount(account.balance))}</span>
        </button>`;
    }).join('');
    productList.querySelectorAll('.product-card').forEach((card) => {
      card.addEventListener('click', () => selectAccount(card.getAttribute('data-account-id')));
    });
  }

  function fillOriginSelect(preferredId) {
    fromAccountSelect.innerHTML = '';
    if (!accountsCache.length) {
      const empty = document.createElement('option');
      empty.value = '';
      empty.textContent = 'Sin cuentas disponibles';
      fromAccountSelect.appendChild(empty);
      return;
    }
    accountsCache.forEach((account) => {
      const option = document.createElement('option');
      option.value = account.account_id;
      option.textContent = `${productName(account.currency)} · ${account.account_id}`;
      fromAccountSelect.appendChild(option);
    });
    if (preferredId && accountsCache.some((account) => account.account_id === preferredId)) {
      fromAccountSelect.value = preferredId;
    }
  }

  function renderHistory(transfers) {
    const container = document.getElementById('transfers-history');
    if (!transfers || !transfers.length) {
      container.innerHTML = '<div class="empty-state"><p>No hay movimientos recientes en esta cuenta.</p></div>';
      return;
    }
    const rows = transfers.map((tx) => {
      const badge = tx.status === 'COMPLETED' ? 'badge--completed' : 'badge--neutral';
      return `
        <tr>
          <td>${escapeHtml(formatDate(tx.created_at))}</td>
          <td>${escapeHtml(tx.from_account)}</td>
          <td>${escapeHtml(tx.to_account)}</td>
          <td class="amount">${escapeHtml(formatAmount(tx.amount))} ${escapeHtml(tx.currency)}</td>
          <td>${escapeHtml(formatAmount(tx.fee))} ${escapeHtml(tx.currency)}</td>
          <td><span class="badge ${badge}">${escapeHtml(tx.status)}</span></td>
        </tr>`;
    }).join('');
    container.innerHTML = `
      <table class="history-table" aria-label="Historial de transferencias recientes">
        <thead>
          <tr>
            <th scope="col">Fecha</th>
            <th scope="col">Origen</th>
            <th scope="col">Destino</th>
            <th scope="col">Monto</th>
            <th scope="col">Comisión</th>
            <th scope="col">Estado</th>
          </tr>
        </thead>
        <tbody>${rows}</tbody>
      </table>`;
  }

  async function loadBalance(accountId) {
    if (!accountId) {
      balanceDisplay.textContent = '—';
      balanceCurrency.textContent = '';
      balanceAccountId.textContent = '';
      return;
    }
    try {
      const response = await apiFetch(`/api/v1/accounts/${encodeURIComponent(accountId)}`);
      if (response.status === 401) { logout(); return; }
      if (!response.ok) {
        balanceDisplay.textContent = '—';
        return;
      }
      const account = await response.json();
      balanceDisplay.textContent = formatAmount(account.balance);
      balanceCurrency.textContent = account.currency;
      balanceAccountId.textContent = account.account_id;
      productNameEl.textContent = productName(account.currency);
      markSelectedProduct(account.account_id);
      renderHistory(account.recent_transfers || []);
    } catch (_err) {
      balanceDisplay.textContent = '—';
    }
  }

  function selectAccount(accountId) {
    if (!accountId) return;
    fromAccountSelect.value = accountId;
    const account = accountsCache.find((item) => item.account_id === accountId);
    if (account) {
      currencySelect.value = account.currency;
      productNameEl.textContent = productName(account.currency);
    }
    markSelectedProduct(accountId);
    [fromAccountSelect, toAccountInput, amountInput, currencySelect].forEach(clearFieldError);
    setAlert(errorToast, '', false);
    loadBalance(accountId);
  }

  async function loadAccounts(preferredId) {
    try {
      const response = await apiFetch('/api/v1/accounts');
      if (response.status === 401) { logout(); return; }
      if (!response.ok) throw new Error('accounts');
      accountsCache = await response.json();
      fillOriginSelect(preferredId);
      renderProducts(fromAccountSelect.value);
      const selected = accountsCache.find((account) => account.account_id === fromAccountSelect.value);
      if (selected) currencySelect.value = selected.currency;
      await loadBalance(fromAccountSelect.value);
    } catch (_err) {
      fromAccountSelect.innerHTML = '<option value="">No se pudieron cargar las cuentas</option>';
      productList.innerHTML = '<p class="product-grid__empty">No pudimos consultar tus productos.</p>';
      setAlert(errorToast, 'No pudimos cargar tus cuentas. Actualiza la página e inténtalo de nuevo.', true);
    }
  }

  fromAccountSelect.addEventListener('change', () => {
    selectAccount(fromAccountSelect.value);
  });

  function localTransferErrors() {
    const errors = [];
    if (!fromAccountSelect.value.trim()) {
      errors.push([fromAccountSelect, 'Selecciona la cuenta origen.']);
    }
    if (!toAccountInput.value.trim()) {
      errors.push([toAccountInput, 'Ingresa la cuenta destino.']);
    }
    const amount = amountInput.value.trim();
    if (!amount) {
      errors.push([amountInput, 'Ingresa el monto a transferir.']);
    } else if (!/^\d+(\.\d{1,2})?$/.test(amount)) {
      errors.push([amountInput, 'Ingresa un monto válido con hasta dos decimales.']);
    }
    return errors;
  }

  function fieldForBusinessMessage(detail) {
    const text = detail.toLowerCase();
    if (text.includes('misma cuenta') || text.includes('no existen')) return toAccountInput;
    if (text.includes('monto') || text.includes('saldo')) return amountInput;
    if (text.includes('currency') || text.includes('moneda')) return currencySelect;
    if (text.includes('origen')) return fromAccountSelect;
    return null;
  }

  transferForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    clearTransferErrors();
    const localErrors = localTransferErrors();
    if (localErrors.length) {
      localErrors.forEach(([input, message]) => showFieldError(input, message));
      setAlert(errorToast, 'Revisa los campos marcados para continuar.', true);
      return;
    }

    const sourceId = fromAccountSelect.value;
    setButtonLoading(submitBtn, true, 'Transferir');
    try {
      const response = await apiFetch('/api/v1/transfers', {
        method: 'POST',
        headers: { 'Idempotency-Key': generateUUID() },
        body: JSON.stringify({
          from_account: sourceId,
          to_account: toAccountInput.value.trim(),
          amount: amountInput.value.trim(),
          currency: currencySelect.value,
        }),
      });
      if (response.ok || response.status === 201) {
        const data = await response.json();
        const message = `Se debitaron ${formatAmount(data.amount)} ${data.currency}. Comisión: ${formatAmount(data.fee)} ${data.currency}.`;
        transferForm.reset();
        setAlert(successToast, message, true);
        await loadAccounts(sourceId);
        return;
      }
      if (response.status === 401) { logout(); return; }
      const err = await response.json().catch(() => ({}));
      applyDetailToFields(err.detail);
      const message = formatApiDetail(err.detail);
      if (typeof err.detail === 'string') {
        const field = fieldForBusinessMessage(err.detail);
        if (field) showFieldError(field, message);
      }
      setAlert(errorToast, message, true);
    } catch (_err) {
      setAlert(errorToast, 'No hay conexión con el banco. Inténtalo de nuevo.', true);
    } finally {
      setButtonLoading(submitBtn, false, 'Transferir');
    }
  });

  loadAccounts();
}

document.addEventListener('DOMContentLoaded', () => {
  LoginController();
  TransfersController();
});
