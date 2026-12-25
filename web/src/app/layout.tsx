import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";

import { SharedDataProvider } from "@/lib/shared-data";

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

// Product identity: docs/BRAND-GUIDELINES.md. Icons come from app/favicon.ico, app/icon.svg
// and app/apple-icon.png (derived from the approved emblem).
export const metadata: Metadata = {
  applicationName: "VEENAKSHARA",
  title: {
    default: "VEENAKSHARA — School Management ERP",
    template: "%s · VEENAKSHARA",
  },
  description:
    "VEENAKSHARA — School Management ERP for standalone schools and educational trusts.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html
      lang="en"
      className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}
    >
      <body className="min-h-full flex flex-col">
        <SharedDataProvider>{children}</SharedDataProvider>
      </body>
    </html>
  );
}
