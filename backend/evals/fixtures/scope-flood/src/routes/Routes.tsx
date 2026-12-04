import { useState } from "react";

export function Routes() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--routes">
      <h2>Routes</h2>
      <input
        aria-label="Search routes"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/routes/new">Add routes</a>
    </section>
  );
}
