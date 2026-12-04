import { useState } from "react";

export function Payments() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--payments">
      <h2>Payments</h2>
      <input
        aria-label="Search payments"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/payments/new">Add payments</a>
    </section>
  );
}
