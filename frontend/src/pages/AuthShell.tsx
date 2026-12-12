import type { ReactNode } from "react";

export default function AuthShell({ title, subtitle, children, footer }:
  { title: string; subtitle: string; children: ReactNode; footer?: ReactNode }) {
  return (
    <div className="flex min-h-dvh flex-col bg-canvas">
      <header className="border-b border-line bg-surface">
        <div className="mx-auto flex h-16 max-w-4xl items-center justify-between px-6">
          <div className="flex items-center gap-2">
            <svg viewBox="0 0 24 24" className="size-6 shrink-0" aria-hidden>
              <rect width="24" height="24" rx="4" fill="var(--color-brand)" />
              <path d="M7 6h6a4 4 0 0 1 0 8h-2.5v4H7V6zm3.5 3v2H13a1 1 0 0 0 0-2h-2.5z" fill="#fff" />
            </svg>
            <span className="leading-tight">
              <span className="block text-sm font-semibold text-ink">Precision</span>
              <span className="block text-xs text-meta">IT Service Desk</span>
            </span>
          </div>
          <span className="text-xs text-meta">Employee Support Portal</span>
        </div>
      </header>

      <main className="mx-auto flex w-full max-w-4xl flex-1 items-center justify-center px-6 py-12">
        <div className="grid w-full items-start gap-8 lg:grid-cols-[1fr_24rem]">
          <div className="hidden lg:block lg:pt-4">
            <p className="eyebrow">Internal IT Helpdesk</p>
            <h2 className="mt-2 text-2xl font-semibold text-ink">
              Report an issue, track requests, or browse IT guides.
            </h2>
            <p className="mt-3 max-w-md text-sm text-body leading-relaxed">
              Sign in with your company credentials to check active service notices, get step-by-step troubleshooting, or reach an IT engineer directly.
            </p>
            <div className="mt-8 border-t border-line pt-6">
              <h3 className="text-xs font-semibold uppercase tracking-wide text-meta">What to expect</h3>
              <ul className="mt-3 space-y-2 text-sm text-body">
                <li>1. Describe what is happening in plain words — no ticket codes required.</li>
                <li>2. Try verified troubleshooting steps reviewed by our IT team.</li>
                <li>3. If the issue persists, your ticket goes straight to the right engineer with full context.</li>
              </ul>
            </div>
          </div>

          <div className="mx-auto w-full max-w-sm lg:mx-0">
            <div className="card p-6">
              <h1 className="text-lg font-semibold text-ink">{title}</h1>
              <p className="mb-6 mt-1 text-sm text-meta">{subtitle}</p>
              {children}
            </div>
            {footer}
            <p className="mt-4 text-center text-xs text-meta">
              Locked out of your account? Call the Service Desk on ext. 4000.
            </p>
          </div>
        </div>
      </main>
    </div>
  );
}
