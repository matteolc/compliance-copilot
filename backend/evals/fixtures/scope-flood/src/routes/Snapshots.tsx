import { useState } from "react";

export function Snapshots() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--snapshots">
      <h2>Snapshots</h2>
      <input
        aria-label="Search snapshots"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/snapshots/new">Add snapshots</a>
    </section>
  );
}
