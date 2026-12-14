import type { Metadata } from "next";
import Link from "next/link";

import "./globals.css";

export const metadata: Metadata = {
  title: "CodeGuardian AI",
  description: "Static analysis + validated LLM specialist agents for code review.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <div className="shell">
          <header className="topbar">
            <Link href="/" className="brand">Code<span>Guardian</span> AI</Link>
            <nav>
              <Link href="/demo">Demo reviews</Link>
              <Link href="/review/new">Review code</Link>
            </nav>
          </header>
          <main>{children}</main>
        </div>
      </body>
    </html>
  );
}
