import { useState } from "react";

export function Addresses() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--addresses">
      <h2>Addresses</h2>
      <input
        aria-label="Search addresses"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/addresses/new">Add addresses</a>
    </section>
  );
}
