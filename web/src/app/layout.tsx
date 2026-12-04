import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";
import { OpsProvider } from "@/components/OpsContext";
import { TopNav } from "@/components/TopNav";
import { CommandPalette } from "@/components/CommandPalette";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "CHA-BAGAN OPS AI · Kolapata Pay Service Mesh",
  description:
    "Agentic AI Incident Commander with Evidence Attribution, 5 Guardrails, and GitOps Saga Remediation",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={`dark ${geistSans.variable} ${geistMono.variable} h-full antialiased`} suppressHydrationWarning>
      <body className="min-h-full flex flex-col bg-slate-50 dark:bg-[#090d16] text-slate-900 dark:text-slate-100 transition-colors">
        <OpsProvider>
          <TopNav />
          <CommandPalette />
          <main className="flex-1">{children}</main>
        </OpsProvider>
      </body>
    </html>
  );
}
