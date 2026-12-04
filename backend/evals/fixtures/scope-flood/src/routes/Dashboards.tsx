import { useState } from "react";

export function Dashboards() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--dashboards">
      <h2>Dashboards</h2>
      <input
        aria-label="Search dashboards"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/dashboards/new">Add dashboards</a>
    </section>
  );
}
