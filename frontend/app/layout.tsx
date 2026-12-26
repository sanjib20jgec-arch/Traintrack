import type { Metadata } from "next";
import { I18nProvider } from "../components/I18nProvider";
import "./globals.css";

export const metadata: Metadata = {
  title: "Bharat Rail 2D — Railway Monitoring Digital Twin",
  description:
    "2D vector map of Indian Railways with DEMO simulator or authorized live telemetry. Source and freshness are shown in the dashboard.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body><I18nProvider>{children}</I18nProvider></body>
    </html>
  );
}
