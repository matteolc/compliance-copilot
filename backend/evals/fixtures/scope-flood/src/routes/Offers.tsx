import { useState } from "react";

export function Offers() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--offers">
      <h2>Offers</h2>
      <input
        aria-label="Search offers"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/offers/new">Add offers</a>
    </section>
  );
}
