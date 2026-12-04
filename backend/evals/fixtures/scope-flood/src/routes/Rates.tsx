import { useState } from "react";

export function Rates() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--rates">
      <h2>Rates</h2>
      <input
        aria-label="Search rates"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/rates/new">Add rates</a>
    </section>
  );
}
