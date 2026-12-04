import { useState } from "react";

export function Contracts() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--contracts">
      <h2>Contracts</h2>
      <input
        aria-label="Search contracts"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/contracts/new">Add contracts</a>
    </section>
  );
}
