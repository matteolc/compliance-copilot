import { useState } from "react";

export function Quotes() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--quotes">
      <h2>Quotes</h2>
      <input
        aria-label="Search quotes"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/quotes/new">Add quotes</a>
    </section>
  );
}
