import { useState } from "react";

export function Sessions() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--sessions">
      <h2>Sessions</h2>
      <input
        aria-label="Search sessions"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/sessions/new">Add sessions</a>
    </section>
  );
}
