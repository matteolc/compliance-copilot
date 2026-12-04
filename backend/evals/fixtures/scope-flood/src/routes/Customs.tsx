import { useState } from "react";

export function Customs() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--customs">
      <h2>Customs</h2>
      <input
        aria-label="Search customs"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/customs/new">Add customs</a>
    </section>
  );
}
