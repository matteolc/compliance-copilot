import { useState } from "react";

export function Alerts() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--alerts">
      <h2>Alerts</h2>
      <input
        aria-label="Search alerts"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/alerts/new">Add alerts</a>
    </section>
  );
}
