import { HealthStatus } from "@/components/HealthStatus";

export default function Home() {
  return (
    <main className="mx-auto flex min-h-screen max-w-2xl flex-col justify-center gap-6 px-6">
      <header>
        <p className="font-mono text-xs uppercase tracking-widest text-muted">TrustChain AI</p>
        <h1 className="mt-2 text-2xl font-semibold">Officer console</h1>
        <p className="mt-2 text-sm text-muted">
          Scaffold build. The console pages are not built yet; this page only confirms that the
          UI can reach the API.
        </p>
      </header>
      <HealthStatus />
    </main>
  );
}
