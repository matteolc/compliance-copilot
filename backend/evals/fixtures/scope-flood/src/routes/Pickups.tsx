import { useState } from "react";

export function Pickups() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--pickups">
      <h2>Pickups</h2>
      <input
        aria-label="Search pickups"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/pickups/new">Add pickups</a>
    </section>
  );
}
