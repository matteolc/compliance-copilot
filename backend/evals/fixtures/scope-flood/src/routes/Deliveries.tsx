import { useState } from "react";

export function Deliveries() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--deliveries">
      <h2>Deliveries</h2>
      <input
        aria-label="Search deliveries"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/deliveries/new">Add deliveries</a>
    </section>
  );
}
