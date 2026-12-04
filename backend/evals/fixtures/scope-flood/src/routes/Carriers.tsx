import { useState } from "react";

export function Carriers() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--carriers">
      <h2>Carriers</h2>
      <input
        aria-label="Search carriers"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/carriers/new">Add carriers</a>
    </section>
  );
}
