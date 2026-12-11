import { Suspense } from "react";
import { ClientView } from "@/components/api-client-ui";
import { Loading } from "../../../desk/ui";

export default function CompanyApiClientPage({ params }: PageProps<"/company/api/[id]">) {
  return <Suspense fallback={<Loading />}><Client params={params} /></Suspense>;
}

async function Client({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <ClientView id={id} staff={false} />;
}
