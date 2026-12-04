import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "TrustChain AI",
  description: "Self-auditing decision engine for personal-loan underwriting. Synthetic data.",
};

// Fonts are the system stack (Tailwind defaults). next/font/google is avoided on purpose:
// it downloads fonts at build time and the app must build and run without internet access.
export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body className="antialiased">{children}</body>
    </html>
  );
}
