import { useState } from "react";

export function Statements() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--statements">
      <h2>Statements</h2>
      <input
        aria-label="Search statements"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/statements/new">Add statements</a>
    </section>
  );
}
