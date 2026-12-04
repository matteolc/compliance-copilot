import { useState } from "react";

export function Limits() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--limits">
      <h2>Limits</h2>
      <input
        aria-label="Search limits"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/limits/new">Add limits</a>
    </section>
  );
}
