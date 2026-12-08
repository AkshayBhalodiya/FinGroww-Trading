import type { Metadata } from "next";
import { Footer } from "@/components/Footer";
import { Navbar } from "@/components/Navbar";
import { TickerRibbon } from "@/components/TickerRibbon";
import "@/styles/globals.css";

export const metadata: Metadata = {
  title: "FinGroww — AI Trading Intelligence, Options Terminal & Autonomous Algo Swarm",
  description: "Master Indian stock and options trading with ₹1,00,000 free AI paper trading and live NSE analytics.",
  icons: { icon: "/favicon.ico" },
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en" data-theme="dark">
      <body>
        <TickerRibbon />
        <Navbar />
        <main className="container" style={{ paddingTop: 24, paddingBottom: 32 }}>
          {children}
        </main>
        <Footer />
      </body>
    </html>
  );
}
