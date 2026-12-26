import type { Metadata } from "next";
import { I18nProvider } from "../components/I18nProvider";
import "./globals.css";

export const metadata: Metadata = {
  title: "Bharat Rail 2D — Railway Monitoring Digital Twin (DEMO)",
  description:
    "2D vector map of Indian Railways with simulated live telemetry. DEMO data — not a live NTES feed.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body><I18nProvider>{children}</I18nProvider></body>
    </html>
  );
}
