import { useState } from "react";

export function Suppliers() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--suppliers">
      <h2>Suppliers</h2>
      <input
        aria-label="Search suppliers"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/suppliers/new">Add suppliers</a>
    </section>
  );
}
