import type { ReactNode } from "react";

/** Layout for content pages (terms, privacy, help): a title band and readable text with a side index. */
export function InfoPage({ eyebrow, title, intro, toc, children }: {
  eyebrow: string; title: string; intro?: ReactNode; toc?: [string, string][]; children: ReactNode;
}) {
  return (
    <div className="flex flex-col gap-8">
      <header className="relative left-1/2 -mt-8 w-screen -translate-x-1/2 bg-[linear-gradient(135deg,var(--brand),var(--brand-deep))] text-white">
        <div className="mx-auto max-w-6xl px-6 py-12">
          <span className="text-xs font-semibold uppercase tracking-widest text-white/70">{eyebrow}</span>
          <h1 className="mt-1 text-4xl font-semibold">{title}</h1>
          {intro && <p className="mt-3 max-w-2xl text-white/80">{intro}</p>}
        </div>
      </header>
      <div className={`grid gap-10 ${toc ? "lg:grid-cols-[14rem_1fr]" : ""}`}>
        {toc && (
          <nav className="hidden flex-col gap-2 text-sm lg:flex lg:sticky lg:top-24 lg:self-start">
            {toc.map(([id, label]) => <a key={id} href={`#${id}`} className="text-slate-500 hover:text-brand">{label}</a>)}
          </nav>
        )}
        <article className="prose-info flex max-w-3xl flex-col gap-6 text-[15px] leading-relaxed text-slate-700">{children}</article>
      </div>
    </div>
  );
}

export function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section id={id} className="scroll-mt-24 flex flex-col gap-2">
      <h2 className="text-xl font-semibold text-slate-900">{title}</h2>
      {children}
    </section>
  );
}
