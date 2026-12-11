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
