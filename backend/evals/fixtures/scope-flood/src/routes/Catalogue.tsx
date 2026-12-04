import { useState } from "react";

export function Catalogue() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--catalogue">
      <h2>Catalogue</h2>
      <input
        aria-label="Search catalogue"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/catalogue/new">Add catalogue</a>
    </section>
  );
}
