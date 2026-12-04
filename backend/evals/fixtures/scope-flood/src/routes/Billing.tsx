import { useState } from "react";

export function Billing() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--billing">
      <h2>Billing</h2>
      <input
        aria-label="Search billing"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/billing/new">Add billing</a>
    </section>
  );
}
