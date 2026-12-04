import { useState } from "react";

export function Backups() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--backups">
      <h2>Backups</h2>
      <input
        aria-label="Search backups"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/backups/new">Add backups</a>
    </section>
  );
}
