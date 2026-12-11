import { Suspense } from "react";
import { currentTenant } from "@/lib/tenant";
import { LoginForm } from "./login-form";

export default function LoginPage() {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-6 py-6">
      <Suspense>
        <Login />
      </Suspense>
    </div>
  );
}

async function Login() {
  const tenant = await currentTenant();
  return <LoginForm allowSignup={tenant?.customer_signup ?? false} />;
}
