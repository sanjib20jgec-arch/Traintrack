import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Bharat Rail 3D — Railway Monitoring Digital Twin (DEMO)",
  description:
    "3D Cesium globe of Indian Railways with simulated live telemetry. DEMO data — not a live NTES feed.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <head>
        <link rel="stylesheet" href="/cesium/Widgets/widgets.css" />
      </head>
      <body>{children}</body>
    </html>
  );
}
