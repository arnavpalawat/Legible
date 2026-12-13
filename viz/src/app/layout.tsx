import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Legible — RL Loop Visualizer",
  description: "Watch a Whop store page optimize itself in real time",
};

export default function RootLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} h-full antialiased dark`}
    >
      <body className="min-h-screen bg-[var(--bg)] text-[var(--text)] overflow-hidden">
        <div className="aura-bg">
          <div className="aura-orb-3" />
        </div>
        <div className="relative z-10">{children}</div>
      </body>
    </html>
  );
}
