/**
 * app.js — Lógica de cliente para el Portal de Transferencias.
 *
 * Pantallas:
 *   /login     → LoginController  (autenticación JWT)
 *   /transfers → TransfersController (saldo, formulario, historial)
 *
 * Convenciones:
 *  - Sin frameworks externos; Vanilla JS modular.
 *  - Token almacenado en sessionStorage (no localStorage) para evitar
 *    persistencia entre pestañas en ambientes de prueba.
 *  - Generación de Idempotency-Key UUID por operación (crypto.randomUUID).
 *  - Botón siempre rehabilitado en bloque finally.
 */

'use strict';

/* ================================================================
   Utilidades comunes
   ================================================================ */

/** @returns {string|null} Token Bearer almacenado en la sesión. */
function getToken() {
  return sessionStorage.getItem('access_token');
}

/** @param {string} token - JWT a persistir. */
function saveToken(token) {
  sessionStorage.setItem('access_token', token);
}

/** @param {string} username - Nombre de usuario a persistir. */
function saveUsername(username) {
  sessionStorage.setItem('username', username);
}

/** @returns {string} Username almacenado o cadena vacía. */
function getUsername() {
  return sessionStorage.getItem('username') || '';
}

/** Elimina la sesión y redirige al login. */
function logout() {
  sessionStorage.clear();
  window.location.href = '/login';
}

/**
 * Genera un UUID v4 usando la API Crypto del navegador.
 * @returns {string} UUID en formato estándar.
 */
function generateUUID() {
  if (typeof crypto !== 'undefined' && crypto.randomUUID) {
    return crypto.randomUUID();
  }
  /* Fallback para entornos sin crypto.randomUUID */
  return 'xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx'.replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    return (c === 'x' ? r : (r & 0x3) | 0x8).toString(16);
  });
}

/**
 * Realiza una petición fetch con cabeceras JSON y Authorization opcional.
 *
 * @param {string} url - URL del endpoint.
 * @param {RequestInit} options - Opciones de fetch.
 * @returns {Promise<Response>} Respuesta HTTP.
 */
async function apiFetch(url, options = {}) {
  const token = getToken();
  const headers = { 'Content-Type': 'application/json', ...(options.headers || {}) };
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }
  return fetch(url, { ...options, headers });
}

/**
 * Muestra u oculta una alerta en pantalla.
 *
 * @param {HTMLElement} el - Elemento contenedor de la alerta.
 * @param {string} message - Mensaje a mostrar.
 * @param {boolean} visible - Visibilidad deseada.
 */
function setAlert(el, message, visible) {
  const msgEl = el.querySelector('span:last-child');
  if (msgEl && message) {
    msgEl.textContent = message;
  }
  el.classList.toggle('is-visible', visible);
}

/**
 * Habilita o deshabilita un botón mostrando un spinner de carga.
 *
 * @param {HTMLButtonElement} btn - Botón a modificar.
 * @param {boolean} loading - Si true, deshabilita y muestra spinner.
 * @param {string} label - Texto original del botón para restaurarlo.
 */
function setButtonLoading(btn, loading, label) {
  btn.disabled = loading;
  if (loading) {
    btn.innerHTML = '<span class="spinner" aria-hidden="true"></span> Procesando…';
  } else {
    btn.textContent = label;
  }
}

/* ================================================================
   LoginController — Pantalla /login
   ================================================================ */

function LoginController() {
  const form = document.getElementById('login-form');
  if (!form) return; /* No estamos en /login */

  /* Si ya hay token activo, redirigir directamente */
  if (getToken()) {
    window.location.href = '/transfers';
    return;
  }

  const usernameInput = document.getElementById('username');
  const passwordInput = document.getElementById('password');
  const loginBtn      = document.getElementById('login-button');
  const errorAlert    = document.getElementById('login-error');

  form.addEventListener('submit', async (event) => {
    event.preventDefault();
    setAlert(errorAlert, '', false);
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
      } else {
        const err = await response.json().catch(() => ({}));
        setAlert(errorAlert, err.detail || 'Credenciales inválidas. Inténtalo de nuevo.', true);
      }
    } catch (_err) {
      setAlert(errorAlert, 'Error de red. Verifica tu conexión e inténtalo de nuevo.', true);
    } finally {
      setButtonLoading(loginBtn, false, 'Iniciar sesión');
    }
  });
}

/* ================================================================
   TransfersController — Pantalla /transfers
   ================================================================ */

function TransfersController() {
  const transferForm = document.getElementById('transfer-form');
  if (!transferForm) return; /* No estamos en /transfers */

  /* Verificar autenticación */
  if (!getToken()) {
    window.location.href = '/login';
    return;
  }

  /* Referencias DOM */
  const fromAccountSelect = document.getElementById('from-account');
  const toAccountInput    = document.getElementById('to-account');
  const amountInput       = document.getElementById('amount');
  const currencySelect    = document.getElementById('currency');
  const submitBtn         = document.getElementById('submit-transfer');
  const successToast      = document.getElementById('success-toast');
  const errorToast        = document.getElementById('error-toast');
  const balanceDisplay    = document.getElementById('balance-display');
  const balanceCurrency   = document.getElementById('balance-currency');
  const balanceAccountId  = document.getElementById('balance-account-id');
  const topbarUsername    = document.getElementById('topbar-username');
  const logoutBtn         = document.getElementById('logout-button');

  topbarUsername.textContent = getUsername();

  logoutBtn.addEventListener('click', logout);

  /* ---- Cargar cuentas del usuario ---- */
  async function loadAccounts() {
    try {
      const response = await apiFetch('/api/v1/accounts');
      if (!response.ok) {
        if (response.status === 401) { logout(); return; }
        throw new Error('Error al cargar cuentas');
      }
      const accounts = await response.json();

      fromAccountSelect.innerHTML = '';
      if (accounts.length === 0) {
        fromAccountSelect.innerHTML = '<option value="">Sin cuentas</option>';
        return;
      }
      accounts.forEach((acc) => {
        const opt = document.createElement('option');
        opt.value = acc.account_id;
        opt.textContent = `${acc.account_id} (${acc.currency})`;
        fromAccountSelect.appendChild(opt);
      });

      /* Seleccionar la primera y cargar su saldo */
      await loadBalance(fromAccountSelect.value);
    } catch (_err) {
      fromAccountSelect.innerHTML = '<option value="">Error al cargar</option>';
    }
  }

  /* ---- Cargar saldo de una cuenta específica ---- */
  async function loadBalance(accountId) {
    if (!accountId) return;
    try {
      const response = await apiFetch(`/api/v1/accounts/${accountId}`);
      if (!response.ok) {
        if (response.status === 401) { logout(); return; }
        balanceDisplay.textContent = '—';
        return;
      }
      const account = await response.json();
      balanceDisplay.textContent   = formatAmount(account.balance);
      balanceCurrency.textContent  = account.currency;
      balanceAccountId.textContent = account.account_id;
      renderHistory(account.recent_transfers || []);
    } catch (_err) {
      balanceDisplay.textContent = '—';
    }
  }

  /* ---- Actualizar saldo al cambiar cuenta origen ---- */
  fromAccountSelect.addEventListener('change', () => {
    loadBalance(fromAccountSelect.value);
  });

  /* ---- Envío del formulario ---- */
  transferForm.addEventListener('submit', async (event) => {
    event.preventDefault();
    setAlert(successToast, '', false);
    setAlert(errorToast, '', false);
    setButtonLoading(submitBtn, true, 'Enviar transferencia');

    const idempotencyKey = generateUUID();

    try {
      const response = await apiFetch('/api/v1/transfers', {
        method: 'POST',
        headers: { 'Idempotency-Key': idempotencyKey },
        body: JSON.stringify({
          from_account: fromAccountSelect.value,
          to_account:   toAccountInput.value.trim(),
          amount:       amountInput.value,
          currency:     currencySelect.value,
        }),
      });

      if (response.ok || response.status === 201) {
        const data = await response.json();
        const msg = `Transferencia completada. Monto: ${data.amount} ${data.currency} · Comisión: ${data.fee} ${data.currency}`;
        setAlert(successToast, msg, true);
        transferForm.reset();
        await loadBalance(fromAccountSelect.value);
      } else {
        const err = await response.json().catch(() => ({}));
        setAlert(errorToast, err.detail || `Error ${response.status} al procesar la transferencia.`, true);
      }
    } catch (_err) {
      setAlert(errorToast, 'Error de red o del servidor. Inténtalo de nuevo.', true);
    } finally {
      setButtonLoading(submitBtn, false, 'Enviar transferencia');
    }
  });

  /* ---- Renderizar historial ---- */
  function renderHistory(transfers) {
    const container = document.getElementById('transfers-history');
    if (!container) return;

    if (!transfers || transfers.length === 0) {
      container.innerHTML = `
        <div class="empty-state">
          <div class="empty-state__icon" aria-hidden="true">📋</div>
          <p>No hay transferencias recientes</p>
        </div>`;
      return;
    }

    const rows = transfers.map((tx) => `
      <tr>
        <td>${formatDate(tx.created_at)}</td>
        <td>${tx.from_account}</td>
        <td>${tx.to_account}</td>
        <td class="amount">${formatAmount(tx.amount)} ${tx.currency}</td>
        <td>${formatAmount(tx.fee)} ${tx.currency}</td>
        <td><span class="badge badge--completed">${tx.status}</span></td>
      </tr>`).join('');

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

  /* ---- Helpers de formato ---- */
  function formatAmount(value) {
    const num = parseFloat(value);
    if (isNaN(num)) return value;
    return num.toLocaleString('es-DO', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  }

  function formatDate(isoString) {
    if (!isoString) return '—';
    const d = new Date(isoString);
    if (isNaN(d.getTime())) return isoString;
    return d.toLocaleDateString('es-DO', {
      day: '2-digit', month: '2-digit', year: 'numeric',
      hour: '2-digit', minute: '2-digit',
    });
  }

  /* ---- Inicialización ---- */
  loadAccounts();
}

/* ================================================================
   Bootstrap: detectar pantalla activa y arrancar el controlador
   ================================================================ */
document.addEventListener('DOMContentLoaded', () => {
  LoginController();
  TransfersController();
});
