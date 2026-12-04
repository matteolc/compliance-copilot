import { useState } from "react";

export function Transfers() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--transfers">
      <h2>Transfers</h2>
      <input
        aria-label="Search transfers"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/transfers/new">Add transfers</a>
    </section>
  );
}
