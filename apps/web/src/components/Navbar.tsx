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
    router.push("/auth");
  };

  const isAdmin = user && ["super_admin", "admin", "support", "analyst"].includes(String(user.role || "").toLowerCase());

  const links = [
    { href: "/", label: "Home" },
    { href: "/ai-auto-paper-trading", label: "AI Paper" },
    { href: "/dashboard", label: "Dashboard" },
    { href: "/options", label: "Options Chain" },
    { href: "/ai-agents", label: "AI Swarm" },
    { href: "/journal", label: "Journal" },
    { href: "/pricing", label: "Plans" },
  ];
  if (isAdmin) links.push({ href: "/admin", label: "Admin" });

  return (
    <header className="site-header">
      <div className="container nav-wrap">
        <Link href="/" style={{ fontWeight: 900, fontSize: 18, letterSpacing: "-0.02em" }}>
          Fin<span style={{ color: "var(--accent-gold)" }}>Groww</span>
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
              <span style={{ fontSize: 12, color: "var(--text-muted)", fontWeight: 700 }}>
                {user.full_name || user.username}
              </span>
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
        </div>
      </div>
    </header>
  );
}
