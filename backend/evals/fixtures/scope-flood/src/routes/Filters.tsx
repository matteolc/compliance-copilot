import { useState } from "react";

export function Filters() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--filters">
      <h2>Filters</h2>
      <input
        aria-label="Search filters"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/filters/new">Add filters</a>
    </section>
  );
}
