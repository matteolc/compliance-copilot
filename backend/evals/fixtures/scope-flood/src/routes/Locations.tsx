import { useState } from "react";

export function Locations() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--locations">
      <h2>Locations</h2>
      <input
        aria-label="Search locations"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/locations/new">Add locations</a>
    </section>
  );
}
