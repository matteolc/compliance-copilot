import { useState } from "react";

export function Labels() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--labels">
      <h2>Labels</h2>
      <input
        aria-label="Search labels"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/labels/new">Add labels</a>
    </section>
  );
}
