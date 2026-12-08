"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { clearAuthSession, getAuthUser } from "@/lib/api";

export function Navbar() {
  const pathname = usePathname();
  const router = useRouter();
  const [theme, setTheme] = useState<"light" | "dark">("dark");
  const [user, setUser] = useState<Record<string, any> | null>(null);
  const [drawerOpen, setDrawerOpen] = useState(false);

  useEffect(() => {
    const saved = (localStorage.getItem("fingroww_theme") as "light" | "dark") || "dark";
    setTheme(saved);
    document.documentElement.setAttribute("data-theme", saved);

    const syncUser = () => setUser(getAuthUser());
    syncUser();
    window.addEventListener("fg-auth-changed", syncUser);
    return () => window.removeEventListener("fg-auth-changed", syncUser);
  }, []);

  const toggleTheme = () => {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    localStorage.setItem("fingroww_theme", next);
    document.documentElement.setAttribute("data-theme", next);
  };

  const handleLogout = () => {
    clearAuthSession();
    setDrawerOpen(false);
    router.push("/auth");
  };

  const isAdmin =
    user && ["super_admin", "admin", "support", "analyst"].includes(String(user.role || "").toLowerCase());

  const links = [
    { href: "/", label: "Home" },
    { href: "/terminal", label: "Live Arena" },
    { href: "/ai-auto-paper-trading", label: "AI Paper" },
    { href: "/today-options", label: "Today's Options" },
    { href: "/options", label: "Options Chain" },
    { href: "/trades", label: "Stock Radar" },
    { href: "/backtest", label: "Backtest" },
    { href: "/ai-agents", label: "AI Swarm" },
    { href: "/pricing", label: "Plans" },
  ];
  if (isAdmin) links.push({ href: "/admin", label: "Admin" });

  return (
    <header className="site-header">
      <div className="container nav-wrap">
        <Link href="/" className="brand" title="FinGroww Home">
          <img src="/img/fingroww-logo-dark.png" alt="FinGroww" className="brand-logo-img brand-logo-dark" />
          <img src="/img/fingroww-logo.png" alt="FinGroww" className="brand-logo-img brand-logo-light" />
        </Link>

        <ul className="nav-links">
          {links.map((l) => (
            <li key={l.href}>
              <Link href={l.href} className={pathname === l.href ? "active" : ""}>
                {l.label}
              </Link>
            </li>
          ))}
        </ul>

        <div className="nav-actions">
          <button type="button" className="btn" onClick={toggleTheme} aria-label="Toggle Theme">
            {theme === "dark" ? "☀️" : "🌙"}
          </button>
          {user ? (
            <>
              <Link href="/dashboard" className="btn" title="Trader Workspace">
                {user.full_name || user.username}
              </Link>
              <button type="button" className="btn" onClick={handleLogout}>
                Logout
              </button>
            </>
          ) : (
            <Link href="/auth" className="btn">
              Sign In
            </Link>
          )}
          <Link href="/ai-auto-paper-trading" className="btn btn-gold">
            AI Paper
          </Link>
          <button
            type="button"
            className="btn mobile-toggle"
            aria-label="Menu"
            onClick={() => setDrawerOpen((v) => !v)}
          >
            ☰
          </button>
        </div>
      </div>

      <div className={`mobile-drawer ${drawerOpen ? "open" : ""}`}>
        {links.map((l) => (
          <Link
            key={l.href}
            href={l.href}
            className={pathname === l.href ? "active" : ""}
            onClick={() => setDrawerOpen(false)}
          >
            {l.label}
          </Link>
        ))}
        <Link href="/journal" onClick={() => setDrawerOpen(false)}>Trading Journal</Link>
        <Link href="/accuracy" onClick={() => setDrawerOpen(false)}>Accuracy &amp; Telemetry</Link>
      </div>
    </header>
  );
}
