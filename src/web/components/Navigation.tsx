"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Home, MessageCircle, User, Leaf, Phone } from "lucide-react";

const navItems = [
  { href: "/", label: "Home", icon: Home },
  { href: "/chat", label: "Chat", icon: MessageCircle },
  { href: "/call", label: "Call", icon: Phone },
  { href: "/profile", label: "Profile", icon: User },
];

export function Navigation() {
  const pathname = usePathname();

  const isActive = (href: string) => {
    if (href === "/") {
      return pathname === href;
    }
    return pathname.startsWith(href);
  };

  return (
    <>
      {/* Desktop Sidebar (> 768px) */}
      <aside className="hidden md:flex fixed left-0 top-0 h-screen w-60 bg-white border-r border-sand-200 flex-col z-50">
        {/* Logo Section - Top */}
        <div className="p-6 border-b border-sand-200">
          <Link 
            href="/" 
            className="flex items-center gap-3 group"
            aria-label="Go to home"
          >
            <div className="w-10 h-10 rounded-xl bg-sage-500 flex items-center justify-center group-active:scale-95 transition-transform">
              <Leaf className="w-6 h-6 text-white" />
            </div>
            <span className="text-xl font-bold text-slate-800">Univox</span>
          </Link>
        </div>

        {/* Navigation Links - Middle */}
        <nav className="flex-1 px-4 py-6" aria-label="Main navigation">
          <ul className="space-y-2">
            {navItems.map((item) => {
              const active = isActive(item.href);
              const Icon = item.icon;
              
              return (
                <li key={item.href}>
                  <Link
                    href={item.href}
                    className={`
                      flex items-center gap-3 px-4 py-3 rounded-xl font-medium
                      transition-all duration-200 min-h-[44px]
                      ${active 
                        ? "bg-sage-100 text-sage-700" 
                        : "text-slate-600 hover:bg-sand-100 active:scale-[0.98]"
                      }
                    `}
                    aria-current={active ? "page" : undefined}
                    role="button"
                  >
                    <Icon className={`w-5 h-5 ${active ? "text-sage-600" : "text-slate-400"}`} />
                    <span>{item.label}</span>
                  </Link>
                </li>
              );
            })}
          </ul>
        </nav>

        {/* Profile Section - Bottom */}
        <div className="p-4 border-t border-sand-200">
          <button 
            className="flex items-center gap-3 w-full px-4 py-3 rounded-xl hover:bg-sand-100 transition-all active:scale-[0.98] min-h-[44px]"
            aria-label="Open profile menu"
          >
            <div className="w-10 h-10 rounded-full bg-sage-200 flex items-center justify-center">
              <User className="w-5 h-5 text-sage-700" />
            </div>
            <div className="flex-1 text-left">
              <p className="font-medium text-slate-800 text-sm">Guest User</p>
              <p className="text-xs text-slate-500">Tap to sign in</p>
            </div>
          </button>
        </div>
      </aside>

      {/* Mobile Bottom Tab Bar (< 768px) */}
      <nav 
        className="md:hidden fixed bottom-0 left-0 right-0 bg-white border-t border-sand-200 z-50 safe-area-bottom"
        aria-label="Mobile navigation"
      >
        <ul className="flex items-center justify-around px-2 py-2">
          {navItems.map((item) => {
            const active = isActive(item.href);
            const Icon = item.icon;
            
            return (
              <li key={item.href} className="flex-1">
                <Link
                  href={item.href}
                  className={`
                    flex flex-col items-center justify-center gap-1 py-2 px-3 rounded-xl
                    transition-all duration-200 min-h-[44px] min-w-[44px]
                    ${active 
                      ? "text-sage-600" 
                      : "text-slate-400 active:scale-[0.98]"
                    }
                  `}
                  aria-current={active ? "page" : undefined}
                  role="button"
                >
                  <div className={`
                    relative p-1.5 rounded-lg transition-all
                    ${active ? "bg-sage-100" : ""}
                  `}>
                    <Icon className="w-6 h-6" />
                    {active && (
                      <span className="absolute -bottom-1 left-1/2 -translate-x-1/2 w-1 h-1 rounded-full bg-sage-500" />
                    )}
                  </div>
                  <span className="text-xs font-medium">{item.label}</span>
                </Link>
              </li>
            );
          })}
        </ul>
      </nav>
    </>
  );
}
