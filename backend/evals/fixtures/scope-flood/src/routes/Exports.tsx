import { useState } from "react";

export function Exports() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--exports">
      <h2>Exports</h2>
      <input
        aria-label="Search exports"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/exports/new">Add exports</a>
    </section>
  );
}
