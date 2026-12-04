import { useState } from "react";

export function Taxes() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--taxes">
      <h2>Taxes</h2>
      <input
        aria-label="Search taxes"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/taxes/new">Add taxes</a>
    </section>
  );
}
