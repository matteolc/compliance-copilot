import { useState } from "react";

export function Inventory() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--inventory">
      <h2>Inventory</h2>
      <input
        aria-label="Search inventory"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/inventory/new">Add inventory</a>
    </section>
  );
}
