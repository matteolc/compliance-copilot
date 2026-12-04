import { useState } from "react";

export function Vendors() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--vendors">
      <h2>Vendors</h2>
      <input
        aria-label="Search vendors"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/vendors/new">Add vendors</a>
    </section>
  );
}
