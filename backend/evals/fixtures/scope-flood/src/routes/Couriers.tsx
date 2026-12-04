import { useState } from "react";

export function Couriers() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--couriers">
      <h2>Couriers</h2>
      <input
        aria-label="Search couriers"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/couriers/new">Add couriers</a>
    </section>
  );
}
