import { useState } from "react";

export function Branches() {
  const [query, setQuery] = useState("");

  return (
    <section className="route route--branches">
      <h2>Branches</h2>
      <input
        aria-label="Search branches"
        value={query}
        onChange={(event) => setQuery(event.target.value)}
      />
      <button type="button" onClick={() => setQuery("")}>
        Clear
      </button>
      <a href="/branches/new">Add branches</a>
    </section>
  );
}
