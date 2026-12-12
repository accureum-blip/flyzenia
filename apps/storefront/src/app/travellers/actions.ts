"use server";

import { serverApi, type ApiProblem, type Schemas } from "@flyzenia/web-core/server";
import { refresh } from "next/cache";

export interface TravellerState {
  error?: string;
  ok?: string;
}

type TravellerIn = Schemas["TravellerIn"];

function describe(problem: ApiProblem | undefined): string {
  const errors = problem?.errors as { loc: (string | number)[]; msg: string }[] | undefined;
  if (errors?.length) return errors.map((e) => `${e.loc.slice(1).join(" › ")}: ${e.msg}`).join("; ");
  return problem?.detail ?? "Something went wrong. Please try again.";
}

export async function addTraveller(_: TravellerState, form: FormData): Promise<TravellerState> {
  const f = (k: string) => {
    const v = String(form.get(k) ?? "").trim();
    return v === "" ? null : v;
  };
  const doc = f("document_number");
  const nationality = f("nationality")?.toUpperCase() ?? null;
  const body: TravellerIn = {
    title: f("title") as TravellerIn["title"],
    given_name: f("given_name") ?? "",
    family_name: f("family_name") ?? "",
    date_of_birth: f("date_of_birth"),
    gender: (f("gender") ?? "unspecified") as TravellerIn["gender"],
    nationality,
    document_type: doc ? "passport" : null,
    document_number: doc,
    document_expiry: f("document_expiry"),
    document_country: doc ? nationality : null,
  };
  const api = await serverApi({ storefront: true });
  const { error } = await api.POST("/v1/me/travellers", { body });
  refresh();
  return error ? { error: describe(error as ApiProblem) } : { ok: `${body.given_name} ${body.family_name} saved` };
}

export async function removeTraveller(_: TravellerState, form: FormData): Promise<TravellerState> {
  const api = await serverApi({ storefront: true });
  const { error } = await api.DELETE("/v1/me/travellers/{traveller_id}", {
    params: { path: { traveller_id: String(form.get("traveller_id")) } },
  });
  refresh();
  return error ? { error: describe(error as ApiProblem) } : {};
}
