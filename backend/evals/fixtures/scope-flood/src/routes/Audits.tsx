import { useState } from "react";

export function Audits() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--audits">
      <h2>Audits</h2>
      <input
        aria-label="Search audits"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/audits/new">Add audits</a>
    </section>
  );
}
