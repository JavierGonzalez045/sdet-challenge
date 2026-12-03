import { randomBytes, pbkdf2Sync, randomUUID } from "node:crypto";
import Database from "better-sqlite3";
import Decimal from "decimal.js";
import { getSettings } from "../config/settings";
import {
  calculateTransferFee,
  decimalToCents,
  quantizeMoney,
  toDecimal,
} from "./money";

const PBKDF2_ITERATIONS = 120_000;
const SALT_BYTES = 16;
const HASH_BYTES = 32;

/** Cuenta bancaria de prueba con saldo inicial conocido. */
export type SeededAccount = {
  accountId: string;
  ownerUsername: string;
  currency: string;
  balance: Decimal;
};

/** Usuario de prueba aislado con credenciales y cuentas propias. */
export type SeededUser = {
  username: string;
  password: string;
  accounts: SeededAccount[];
};

/** Par emisor/receptor para escenarios de transferencia. */
export type TransferActors = {
  sender: SeededUser;
  recipient: SeededUser;
};

/** Fila de transferencia leída desde SQLite. */
export type TransferRow = {
  amount: string;
  fee: string;
  total_debited: string;
  currency: string;
  status: string;
};

/**
 * Hash PBKDF2-HMAC-SHA256 compatible con `app/auth.hash_password`.
 *
 * @param password - Contraseña en texto plano.
 */
export function hashPassword(password: string) {
  const salt = randomBytes(SALT_BYTES);
  const digest = pbkdf2Sync(
    password,
    salt,
    PBKDF2_ITERATIONS,
    HASH_BYTES,
    "sha256",
  );
  return `${salt.toString("hex")}$${digest.toString("hex")}`;
}

/**
 * Abre SQLite en modo solo lectura para aserciones.
 *
 * @param dbPath - Ruta absoluta opcional; usa settings por defecto.
 */
export function openReadonlyDb(dbPath?: string) {
  const target = dbPath ?? getSettings().databasePath;
  return new Database(target, { readonly: true, fileMustExist: true });
}

function openWritableDb(dbPath?: string) {
  const target = dbPath ?? getSettings().databasePath;
  return new Database(target);
}

/**
 * Consulta `balance_cents` de una cuenta (solo lectura).
 *
 * @param accountId - Identificador de la cuenta.
 */
export function getBalanceCents(accountId: string) {
  const db = openReadonlyDb();
  try {
    const row = db
      .prepare("SELECT balance_cents FROM accounts WHERE account_id = ?")
      .get(accountId) as { balance_cents: number } | undefined;
    if (!row) {
      throw new Error(`cuenta no encontrada: ${accountId}`);
    }
    return row.balance_cents;
  } finally {
    db.close();
  }
}

/**
 * Cuenta registros en `transfers` por cuenta origen y/o clave idempotente.
 *
 * @param fromAccount - Cuenta origen opcional.
 * @param idempotencyKey - Clave idempotente opcional.
 */
export function countTransfers(fromAccount?: string, idempotencyKey?: string) {
  let sql = "SELECT COUNT(*) AS total FROM transfers";
  const params: string[] = [];

  if (fromAccount !== undefined && idempotencyKey !== undefined) {
    sql += " WHERE from_account = ? AND idempotency_key = ?";
    params.push(fromAccount, idempotencyKey);
  } else if (fromAccount !== undefined) {
    sql += " WHERE from_account = ?";
    params.push(fromAccount);
  } else if (idempotencyKey !== undefined) {
    sql += " WHERE idempotency_key = ?";
    params.push(idempotencyKey);
  }

  const db = openReadonlyDb();
  try {
    const row = db.prepare(sql).get(...params) as { total: number };
    return row.total;
  } finally {
    db.close();
  }
}

/**
 * Última fila de transfers de una cuenta origen (solo lectura).
 *
 * @param fromAccount - Cuenta origen a filtrar.
 */
export function fetchLatestTransfer(fromAccount: string): TransferRow {
  const sql =
    "SELECT amount, fee, total_debited, currency, status " +
    "FROM transfers WHERE from_account = ? ORDER BY created_at DESC LIMIT 1";
  const db = openReadonlyDb();
  try {
    const row = db.prepare(sql).get(fromAccount) as TransferRow | undefined;
    if (!row) {
      throw new Error(`no se encontró transferencia para ${fromAccount}`);
    }
    return row;
  } finally {
    db.close();
  }
}

type AccountSeed = {
  accountId: string;
  currency: string;
  balance: string;
};

function insertUserWithAccounts(
  username: string,
  password: string,
  accounts: AccountSeed[],
): SeededUser {
  const now = new Date().toISOString();
  const db = openWritableDb();
  const seeded: SeededAccount[] = [];

  try {
    const insertUser = db.prepare(
      "INSERT INTO users (id, username, password_hash, created_at) VALUES (?, ?, ?, ?)",
    );
    const insertAccount = db.prepare(
      "INSERT INTO accounts " +
        "(account_id, owner_username, currency, balance_cents, updated_at) " +
        "VALUES (?, ?, ?, ?, ?)",
    );

    const tx = db.transaction(() => {
      insertUser.run(username, username, hashPassword(password), now);
      for (const account of accounts) {
        const amount = toDecimal(account.balance);
        insertAccount.run(
          account.accountId,
          username,
          account.currency,
          decimalToCents(amount),
          now,
        );
        seeded.push({
          accountId: account.accountId,
          ownerUsername: username,
          currency: account.currency,
          balance: amount,
        });
      }
    });
    tx();
  } finally {
    db.close();
  }

  return { username, password, accounts: seeded };
}

function cleanupUser(username: string, accountIds: string[]) {
  const db = openWritableDb();
  try {
    const tx = db.transaction(() => {
      for (const accountId of accountIds) {
        db.prepare(
          "DELETE FROM transfers WHERE from_account = ? OR to_account = ?",
        ).run(accountId, accountId);
      }
      db.prepare("DELETE FROM idempotency_keys WHERE owner_username = ?").run(
        username,
      );
      for (const accountId of accountIds) {
        db.prepare("DELETE FROM accounts WHERE account_id = ?").run(accountId);
      }
      db.prepare("DELETE FROM users WHERE username = ?").run(username);
    });
    tx();
  } finally {
    db.close();
  }
}

/**
 * Limpia emisor y receptor al finalizar una prueba.
 *
 * @param actors - Par de actores sembrados.
 */
export function cleanupActors(actors: TransferActors) {
  for (const user of [actors.sender, actors.recipient]) {
    cleanupUser(
      user.username,
      user.accounts.map((account) => account.accountId),
    );
  }
}

/** Crea emisor y receptor únicos (UUID) con cuentas DOP y USD. */
export function createUniqueTransferActors(): TransferActors {
  const settings = getSettings();
  const suffix = randomUUID().replace(/-/g, "").slice(0, 12);

  const sender = insertUserWithAccounts(
    `sender_${suffix}`,
    settings.defaultTestPassword,
    [
      {
        accountId: `ACC-S-DOP-${suffix}`,
        currency: "DOP",
        balance: "10000.00",
      },
      { accountId: `ACC-S-USD-${suffix}`, currency: "USD", balance: "5000.00" },
    ],
  );

  const recipient = insertUserWithAccounts(
    `recipient_${suffix}`,
    settings.defaultTestPassword,
    [
      { accountId: `ACC-R-DOP-${suffix}`, currency: "DOP", balance: "1000.00" },
      { accountId: `ACC-R-USD-${suffix}`, currency: "USD", balance: "500.00" },
    ],
  );

  return { sender, recipient };
}

/** Crea emisor con saldo exacto para una sola transferencia de 100.00 + fee. */
export function createLowBalanceActors(): TransferActors {
  const settings = getSettings();
  const suffix = randomUUID().replace(/-/g, "").slice(0, 12);
  const amount = toDecimal("100.00");
  const exactBalance = quantizeMoney(
    amount.plus(calculateTransferFee(amount, settings.transferFeeRate)),
  );

  const sender = insertUserWithAccounts(
    `low_${suffix}`,
    settings.defaultTestPassword,
    [
      {
        accountId: `ACC-LOW-${suffix}`,
        currency: "DOP",
        balance: exactBalance.toFixed(2),
      },
    ],
  );

  const recipient = insertUserWithAccounts(
    `low_r_${suffix}`,
    settings.defaultTestPassword,
    [
      {
        accountId: `ACC-LOW-R-${suffix}`,
        currency: "DOP",
        balance: "50.00",
      },
    ],
  );

  return { sender, recipient };
}
