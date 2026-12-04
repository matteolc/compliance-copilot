import { useState } from "react";

export function Drafts() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--drafts">
      <h2>Drafts</h2>
      <input
        aria-label="Search drafts"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/drafts/new">Add drafts</a>
    </section>
  );
}
