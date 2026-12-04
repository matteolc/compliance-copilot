import { useState } from "react";

export function Charges() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--charges">
      <h2>Charges</h2>
      <input
        aria-label="Search charges"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/charges/new">Add charges</a>
    </section>
  );
}
