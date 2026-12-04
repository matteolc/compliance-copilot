import { useState } from "react";

export function Teams() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--teams">
      <h2>Teams</h2>
      <input
        aria-label="Search teams"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/teams/new">Add teams</a>
    </section>
  );
}
