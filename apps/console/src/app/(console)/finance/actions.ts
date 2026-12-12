"use server";

import { serverApi } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { type FormState, problem, required, text } from "@/lib/forms";

const key = (form: FormData) => ({ "Idempotency-Key": String(form.get("action_key")) });
const partner = (form: FormData) => ({ partner_id: String(form.get("partner_id")) });

/** Partner user: add funds to the wallet by card. */
export async function topUp(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/partner/wallet/top-ups", {
    params: { header: key(form) },
    body: { amount: String(form.get("amount")), payment_token: String(form.get("payment_token")) },
  });
  refresh();
  return error ? problem(error) : { ok: "Funds added to your wallet" };
}

/** Partner user: tell finance about a bank transfer to the platform; the wallet is credited when it arrives. */
export async function notifyBankTransfer(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/partner/wallet/bank-transfers", {
    body: { amount: String(form.get("amount")), reference: required(form, "reference") ?? "", note: text(form, "note") ?? null },
  });
  refresh();
  return error ? problem(error) : { ok: "Thanks. We'll credit your wallet when the money arrives." };
}

/** Finance: the money arrived; credit what was received. */
export async function confirmBankTransfer(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/finance/bank-transfers/{transfer_id}/confirm", {
    params: { path: { transfer_id: String(form.get("transfer_id")) } },
    body: { amount_received: String(form.get("amount_received")), note: text(form, "note") ?? null },
  });
  refresh();
  return error ? problem(error) : { ok: "Wallet credited" };
}

export async function rejectBankTransfer(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/finance/bank-transfers/{transfer_id}/reject", {
    params: { path: { transfer_id: String(form.get("transfer_id")) } },
    body: { reason: required(form, "reason") ?? "" },
  });
  refresh();
  return error ? problem(error) : { ok: "Transfer rejected; the partner was told" };
}

/** Finance: a credit note against an invoice; no amount voids what is outstanding. */
export async function creditInvoice(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const amount = text(form, "amount");
  const { error } = await api.POST("/v1/admin/finance/invoices/{invoice_id}/credit-notes", {
    params: { path: { invoice_id: String(form.get("invoice_id")) } },
    body: { amount: amount ?? null, reason: required(form, "reason") ?? "" },
  });
  refresh();
  return error ? problem(error) : { ok: amount ? "Credit note issued" : "Invoice voided" };
}

/** Finance: charge a lost chargeback to the selling partner's wallet. */
export async function recoverChargeback(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/finance/disputes/{dispute_id}/recover", {
    params: { path: { dispute_id: String(form.get("dispute_id")) } },
  });
  refresh();
  return error ? problem(error) : { ok: "Charged to the partner's wallet" };
}

/** Finance: credit (positive) or debit (negative) a partner wallet. */
export async function adjustWallet(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/partners/{partner_id}/wallet/adjustments", {
    params: { path: partner(form), header: key(form) },
    body: { amount: String(form.get("amount")), reason: required(form, "reason") ?? "" },
  });
  refresh();
  return error ? problem(error) : { ok: "Wallet adjusted" };
}

export async function setCredit(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PUT("/v1/admin/partners/{partner_id}/credit", {
    params: { path: partner(form) },
    body: {
      credit_limit: String(form.get("credit_limit")),
      status: String(form.get("status")) as "active" | "frozen",
      payment_terms_days: Number(form.get("payment_terms_days") ?? 30),
      // Blank: overdue invoices never pause credit
      overdue_grace_days: text(form, "overdue_grace_days") ? Number(text(form, "overdue_grace_days")) : null,
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Credit account updated" };
}

export async function settleCredit(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/partners/{partner_id}/credit/settlements", {
    params: { path: partner(form), header: key(form) },
    body: { amount: String(form.get("amount")), reference: required(form, "reference") ?? "", note: text(form, "note") ?? null },
  });
  refresh();
  return error ? problem(error) : { ok: "Settlement recorded" };
}

export async function payOutEarnings(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/admin/partners/{partner_id}/earnings/payouts", {
    params: { path: partner(form), header: key(form) },
  });
  refresh();
  return error || !data ? problem(error) : { ok: `Paid ${data.amount} into the wallet` };
}

export async function runReconciliation(): Promise<FormState> {
  const api = await serverApi();
  const { data, error } = await api.POST("/v1/admin/reconciliation/runs");
  refresh();
  if (error || !data) return problem(error);
  return data.status === "ok" ? { ok: `All ${data.checks} checks agree with the ledger` }
    : { error: `${data.mismatches.length} mismatch(es) found` };
}

/** Finance: invoice credit activity up to a date (the monthly run does this on the 1st). */
export async function runBilling(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const partnerId = text(form, "partner_id");
  const { data, error } = await api.POST("/v1/admin/finance/invoices/run", {
    body: { period_to: String(form.get("period_to")), partner_id: partnerId ?? null },
  });
  refresh();
  if (error || !data) return problem(error);
  return { ok: data.invoices.length ? `Issued ${data.invoices.map((i) => i.invoice_number).join(", ")}` : "Nothing new to invoice" };
}

/** Finance: record a chargeback the payment provider notified. */
export async function openDispute(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/admin/finance/disputes", {
    body: {
      booking_reference: required(form, "booking_reference") ?? "",
      amount: String(form.get("amount")),
      reason_code: required(form, "reason_code") ?? "",
      provider_reference: text(form, "provider_reference") ?? null,
      note: text(form, "note") ?? null,
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Chargeback recorded" };
}

export async function resolveDispute(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const outcome = String(form.get("outcome")) as "won" | "lost";
  const { error } = await api.POST("/v1/admin/finance/disputes/{dispute_id}/resolve", {
    params: { path: { dispute_id: String(form.get("dispute_id")) } },
    body: { outcome, note: text(form, "note") ?? null, recover_from_partner: false },
  });
  refresh();
  return error ? problem(error) : { ok: outcome === "won" ? "Marked won" : "Marked lost and posted to the ledger" };
}
