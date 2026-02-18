"use client";

import Link from "next/link";
import { FlaskConical, HelpCircle, Menu, X } from "lucide-react";
import { useState } from "react";



export function Navigation() {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);



  return (
    <>
      {/* Science Explorer Top Navigation Bar */}
      <header className="top-nav">
        {/* Logo Section */}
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

        {/* Desktop Navigation Links - Pill Shaped */}
        <nav className="hidden md:flex items-center gap-3" aria-label="Main navigation">
          {/* Navigation items removed - using LabPartner for navigation */}
        </nav>

        {/* Mobile Menu Button */}
        <button 
          className="mobile-menu-btn"
          onClick={() => setMobileMenuOpen(!mobileMenuOpen)}
          aria-label={mobileMenuOpen ? "Close menu" : "Open menu"}
        >
          {mobileMenuOpen ? (
            <X className="w-6 h-6 text-white" />
          ) : (
            <Menu className="w-6 h-6 text-white" />
          )}
        </button>
      </header>

      {/* Mobile Menu Overlay */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 z-40 md:hidden">
          {/* Backdrop */}
          <div 
            className="absolute inset-0 bg-black/50"
            onClick={() => setMobileMenuOpen(false)}
          />
          
          {/* Menu Panel */}
          <nav className="absolute top-[60px] left-4 right-4 bg-white rounded-3xl shadow-chunky p-6 border-4 border-blueberry-500">
            <ul className="space-y-4">
              {/* Ask for Help Button - Mobile */}
              <li>
                <Link
                  href="/chat"
                  onClick={() => setMobileMenuOpen(false)}
                  className="
                    flex items-center gap-4 px-5 py-4 rounded-2xl font-bold text-lg
                    bg-gradient-to-r from-tangerine-500 to-tangerine-600 text-white
                    border-2 border-tangerine-700 shadow-chunky-sm
                    transition-all active:scale-[0.98] active:shadow-none
                  "
                >
                  <div className="p-2 rounded-xl bg-white/20">
                    <HelpCircle className="w-6 h-6" />
                  </div>
                  <span>Ask for Help</span>
                </Link>
              </li>
            </ul>
          </nav>
        </div>
      )}
    </>
  );
}
