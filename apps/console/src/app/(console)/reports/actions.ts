"use server";

import type { Schemas } from "@flyzenia/web-core/server";
import { serverApi } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";
import { type FormState, problem, required, text } from "@/lib/forms";

type In = Schemas["SavedReportIn"];

export async function saveReport(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/reports/saved", {
    body: {
      name: required(form, "name") ?? "",
      report: String(form.get("report")) as In["report"],
      group_by: text(form, "group_by") ?? null,
      channel: text(form, "channel") ?? null,
      tenant_id: text(form, "tenant_id") ?? null,
      product: (text(form, "product") ?? null) as In["product"],
      date_range: String(form.get("date_range")) as In["date_range"],
      schedule: String(form.get("schedule")) as In["schedule"],
    },
  });
  refresh();
  return error ? problem(error) : { ok: "Saved" };
}

export async function scheduleReport(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.PATCH("/v1/reports/saved/{report_id}", {
    params: { path: { report_id: String(form.get("report_id")) } },
    body: { schedule: String(form.get("schedule")) as In["schedule"] },
  });
  refresh();
  return error ? problem(error) : { ok: "Schedule saved" };
}

export async function sendReport(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.POST("/v1/reports/saved/{report_id}/send", {
    params: { path: { report_id: String(form.get("report_id")) } },
  });
  refresh();
  return error ? problem(error) : { ok: "Emailed to you" };
}

export async function deleteReport(_: FormState, form: FormData): Promise<FormState> {
  const api = await serverApi();
  const { error } = await api.DELETE("/v1/reports/saved/{report_id}", {
    params: { path: { report_id: String(form.get("report_id")) } },
  });
  refresh();
  return error ? problem(error) : {};
}
