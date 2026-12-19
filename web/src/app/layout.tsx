import type { Metadata } from "next";
import "./globals.css";

export const metadata: Metadata = {
  title: "Kinshift",
  description: "Cancelled home-care shifts, refilled over chat. A demo on a made-up agency.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-dvh">{children}</body>
    </html>
  );
}
