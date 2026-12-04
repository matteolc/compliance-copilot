import { useState } from "react";

export function Packages() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--packages">
      <h2>Packages</h2>
      <input
        aria-label="Search packages"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/packages/new">Add packages</a>
    </section>
  );
}
