import { useState } from "react";

export function Pricing() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--pricing">
      <h2>Pricing</h2>
      <input
        aria-label="Search pricing"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/pricing/new">Add pricing</a>
    </section>
  );
}
