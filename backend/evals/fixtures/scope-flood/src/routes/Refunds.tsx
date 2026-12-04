import { useState } from "react";

export function Refunds() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--refunds">
      <h2>Refunds</h2>
      <input
        aria-label="Search refunds"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/refunds/new">Add refunds</a>
    </section>
  );
}
