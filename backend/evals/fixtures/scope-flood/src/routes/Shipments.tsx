import { useState } from "react";

export function Shipments() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--shipments">
      <h2>Shipments</h2>
      <input
        aria-label="Search shipments"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/shipments/new">Add shipments</a>
    </section>
  );
}
