import { useState } from "react";

export function Forecasts() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--forecasts">
      <h2>Forecasts</h2>
      <input
        aria-label="Search forecasts"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/forecasts/new">Add forecasts</a>
    </section>
  );
}
