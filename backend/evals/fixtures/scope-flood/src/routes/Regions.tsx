import { useState } from "react";

export function Regions() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--regions">
      <h2>Regions</h2>
      <input
        aria-label="Search regions"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/regions/new">Add regions</a>
    </section>
  );
}
