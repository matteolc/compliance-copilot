import { useState } from "react";

export function Warehouses() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--warehouses">
      <h2>Warehouses</h2>
      <input
        aria-label="Search warehouses"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/warehouses/new">Add warehouses</a>
    </section>
  );
}
