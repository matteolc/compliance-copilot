import { useTranslations } from "next-intl";

export function Header() {
  const t = useTranslations("header");

  return (
    <header className="header">
      <img src="/logo.svg" alt={t("logoAlt")} className="header__logo" />
      <nav aria-label={t("navLabel")}>
        <a href="/orders">{t("orders")}</a>
      </nav>
    </header>
  );
}
