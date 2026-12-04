export function Header() {
  return (
    <header className="header">
      <img src="/logo.svg" alt="Acme Corporation" className="header__logo" />
      <nav>
        <a href="/orders">Orders</a>
        <a href="/account">Account</a>
      </nav>
    </header>
  );
}
