import { useState } from "react";

export function Tracking() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--tracking">
      <h2>Tracking</h2>
      <input
        aria-label="Search tracking"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/tracking/new">Add tracking</a>
    </section>
  );
}
