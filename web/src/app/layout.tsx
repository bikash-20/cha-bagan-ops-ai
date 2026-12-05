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
  title: "Kolapata Ops | Incident workspace",
  description: "Understand service incidents, review evidence, and coordinate safe recovery.",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      <body className="min-h-full flex flex-col bg-[var(--background)] text-slate-900 dark:text-slate-100 transition-colors">
        <OpsProvider>
          <TopNav />
          <CommandPalette />
          <main className="flex-1">{children}</main>
        </OpsProvider>
      </body>
    </html>
  );
}
