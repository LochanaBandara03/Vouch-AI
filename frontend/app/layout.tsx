import type { Metadata } from "next";
import { EB_Garamond, Figtree } from "next/font/google";
import "./globals.css";

const garamond = EB_Garamond({
  subsets: ["latin"],
  style: ["normal", "italic"],
  variable: "--font-garamond",
});
const figtree = Figtree({ subsets: ["latin"], variable: "--font-figtree" });

export const metadata: Metadata = {
  title: {
    default: "Vouch AI | Agents find it. You decide.",
    template: "%s | Vouch AI",
  },
  description:
    "Multi-agent financial audit. Rules find anomalies, every finding carries its evidence, and a human confirms high-risk ones before the report is written.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" className={`${garamond.variable} ${figtree.variable}`} suppressHydrationWarning>
      <body className="min-h-screen bg-mist text-ink antialiased" suppressHydrationWarning>{children}</body>
    </html>
  );
}
