import { useState } from "react";

export function Schedules() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--schedules">
      <h2>Schedules</h2>
      <input
        aria-label="Search schedules"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/schedules/new">Add schedules</a>
    </section>
  );
}
