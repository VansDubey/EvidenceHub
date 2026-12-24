import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useAuth } from "../auth/AuthContext.jsx";

const navigation = [
  { label: "Topic overview", to: "/", end: true },
  { label: "Abstract explorer", to: "/articles" },
  { label: "Research chat", to: "/chat" },
  { label: "Dossiers", to: "/dossiers" },
  { label: "Data quality", to: "/quality" },
];

function NavigationLinks({ layout }) {
  return (
    <nav aria-label="Main navigation" className={`navigation navigation-${layout}`}>
      {navigation.map((item) => (
        <NavLink
          className={({ isActive }) => `navigation-link${isActive ? " is-active" : ""}`}
          end={item.end}
          key={item.to}
          to={item.to}
        >
          {item.label}
        </NavLink>
      ))}
    </nav>
  );
}

function UserSummary({ user }) {
  return (
    <div className="user-summary">
      <span>Signed in as</span>
      <strong>{user?.role === "approver" ? "Approver" : "User"}</strong>
    </div>
  );
}

export function RouteAwareLayout() {
  const { pathname } = useLocation();
  const { user, signOut } = useAuth();
  const useTopBar = pathname === "/chat" || pathname === "/dossiers" || pathname.startsWith("/dossiers/");

  if (useTopBar) {
    return (
      <div className="application-layout layout-topbar">
        <header className="topbar">
          <a className="wordmark" href="/" aria-label="EvidenceHub home">EvidenceHub</a>
          <NavigationLinks layout="topbar" />
          <button className="signout-button" onClick={signOut} type="button">Sign out</button>
        </header>
        <div className="topbar-content"><Outlet /></div>
      </div>
    );
  }

  return (
    <div className="application-layout layout-sidebar">
      <aside className="sidebar">
        <a className="wordmark" href="/" aria-label="EvidenceHub home">EvidenceHub</a>
        <NavigationLinks layout="sidebar" />
        <div className="sidebar-bottom">
          <UserSummary user={user} />
          <button className="signout-button" onClick={signOut} type="button">Sign out</button>
        </div>
      </aside>
      <div className="sidebar-content"><Outlet /></div>
    </div>
  );
}
