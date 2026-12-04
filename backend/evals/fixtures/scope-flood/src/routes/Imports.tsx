import { useState } from "react";

export function Imports() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--imports">
      <h2>Imports</h2>
      <input
        aria-label="Search imports"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/imports/new">Add imports</a>
    </section>
  );
}
