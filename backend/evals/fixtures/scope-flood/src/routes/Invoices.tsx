import { useState } from "react";

export function Invoices() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--invoices">
      <h2>Invoices</h2>
      <input
        aria-label="Search invoices"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/invoices/new">Add invoices</a>
    </section>
  );
}
