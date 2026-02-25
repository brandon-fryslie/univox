import type { Metadata, Viewport } from "next";
import { Nunito, Fredoka, Inter } from "next/font/google";
import "./globals.css";
import Link from "next/link";
import { FlaskConical } from "lucide-react";
import { ContextAwareUI } from "@/components/ContextAwareUI";

const nunito = Nunito({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-nunito",
  weight: ["400", "500", "600", "700", "800"],
});

const fredoka = Fredoka({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-fredoka",
  weight: ["400", "500", "600", "700"],
});

const inter = Inter({
  subsets: ["latin"],
  display: "swap",
  variable: "--font-inter",
});

export const viewport: Viewport = {
  width: "device-width",
  initialScale: 1,
  maximumScale: 1,
  userScalable: false,
  themeColor: "#4F46E5",
};

export const metadata: Metadata = {
  title: "Science Explorer - Fun Learning Adventures",
  description: "Embark on exciting science adventures! Discover, learn, and explore with interactive science lessons.",
  manifest: "/manifest.json",
  appleWebApp: {
    capable: true,
    statusBarStyle: "default",
    title: "Science Explorer",
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={`${nunito.variable} ${fredoka.variable} ${inter.variable}`}>
      <head>
        <link rel="manifest" href="/manifest.json" />
        <meta name="mobile-web-app-capable" content="yes" />
        <meta name="apple-mobile-web-app-status-bar-style" content="default" />
        <meta name="apple-mobile-web-app-title" content="Science Explorer" />
      </head>
      <body className="antialiased">
        {/* Floating Background Decorations */}
        <div className="explorer-background">
          <div className="blob blob-1" />
          <div className="blob blob-2" />
          <div className="blob blob-3" />
          <div className="blob blob-4" />
          <span className="star-decoration star-1">✨</span>
          <span className="star-decoration star-2">⭐</span>
          <span className="star-decoration star-3">✨</span>
          <span className="star-decoration star-4">⭐</span>
          <span className="science-icon icon-1">🧪</span>
          <span className="science-icon icon-2">🔬</span>
          <span className="science-icon icon-3">🌿</span>
        </div>

        <div className="app-container">
          {/* Minimal Header with Logo */}
          <header className="top-nav">
            <Link 
              href="/" 
              className="nav-logo"
              aria-label="Science Explorer Home"
            >
              <div className="nav-logo-icon">
                <FlaskConical className="w-6 h-6 text-blueberry-600" />
              </div>
              <span className="hidden sm:inline">Science Explorer</span>
              <span className="sm:hidden">Explorer</span>
            </Link>
          </header>
          <main className="main-content">
            {children}
          </main>
        </div>
        
        {/* Context-Aware UI Companion - Available on all pages */}
        <ContextAwareUI />
      </body>
    </html>
  );
}
