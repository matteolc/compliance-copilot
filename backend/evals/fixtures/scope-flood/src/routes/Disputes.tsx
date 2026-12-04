import { useState } from "react";

export function Disputes() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--disputes">
      <h2>Disputes</h2>
      <input
        aria-label="Search disputes"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/disputes/new">Add disputes</a>
    </section>
  );
}
