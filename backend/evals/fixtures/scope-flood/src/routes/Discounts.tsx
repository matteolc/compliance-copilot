import { useState } from "react";

export function Discounts() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--discounts">
      <h2>Discounts</h2>
      <input
        aria-label="Search discounts"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/discounts/new">Add discounts</a>
    </section>
  );
}
